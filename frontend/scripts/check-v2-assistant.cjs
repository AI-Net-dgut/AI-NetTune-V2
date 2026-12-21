// 检查独立 V2 请求层：保留非零业务码 data、240 秒预算、请求字段和增量字段解析。
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');

function loadTs(relativePath, requireFor, globals = {}) {
  const source = fs.readFileSync(path.resolve(__dirname, '..', relativePath), 'utf8');
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2023 },
  }).outputText;
  const module = { exports: {} };
  const context = vm.createContext({
    module,
    exports: module.exports,
    require: requireFor,
    console,
    ...globals,
  });
  vm.runInContext(compiled, context, { filename: relativePath });
  return module.exports;
}

function failRequire(id) {
  throw new Error(`测试未提供依赖：${id}`);
}

const contract = loadTs('src/v2/contract.ts', failRequire);
const presentation = loadTs('src/v2/presentation.ts', failRequire);

const successData = {
  status: 'success',
  answer: 'AP-01 弱覆盖 E001 。SINR 均值 1.5dB E002 。',
  tool_calls: 2,
  retry_count: 1,
  initial_violations: ['首次引用缺失'],
  answer_validation: {
    ok: true,
    violations: [],
    cited_evidence: ['E001', 'E002'],
    valid_evidence: ['E001', 'E002'],
    window: { status: 'passed', violations: [] },
    metrics: {
      status: 'passed',
      checked: 2,
      violations: [],
      checks: [
        {
          metric: 'RSRP',
          value: '-91.3',
          unit: 'dBm',
          ap_ids: [],
          references: ['E001'],
          stat: 'mean',
          period: 'current_window',
          sources: ['E001.detail.kpi_evidence.avg_value'],
          ok: true,
        },
        {
          metric: 'SINR',
          value: '1.5',
          unit: 'dB',
          ap_ids: ['AP-01'],
          references: ['E002'],
          stat: 'mean',
          period: 'current_window',
          sources: ['E002.hypothesis.metrics.sinr_avg'],
          ok: true,
        },
      ],
    },
  },
  evidence: [
    {
      id: 'E001',
      tool: 'fault_diagnosis',
      status: 'success',
      cited: true,
      versions: { data_source: 'raw', data_version: 'data-test', config_version: null },
    },
    {
      id: 'E002',
      tool: 'run_registered_test',
      status: 'success',
      cited: true,
      versions: { data_source: 'raw', data_version: 'data-test' },
    },
  ],
  versions: {
    data_source: 'raw',
    data_version: 'data-test',
    config_version: null,
    criteria_version: 'criteria-v1',
  },
  steps: [
    { step: 1, tool: 'fault_diagnosis', status: 'success', evidence_id: 'E001' },
    { step: 2, tool: 'run_registered_test', status: 'success', evidence_id: 'E002' },
  ],
  hypotheses: [
    {
      hypothesis_id: 'h-1',
      statement: 'AP-01 弱覆盖',
      test_id: 'weak_coverage',
      test_name: '弱覆盖检验',
      status: 'refuted',
      verifiable: true,
      evidence_id: 'E002',
      supersedes_id: null,
      superseded_by: 'h-2',
    },
    {
      hypothesis_id: 'h-2',
      statement: 'AP-01 弱覆盖（修订）',
      test_id: 'weak_coverage',
      test_name: '弱覆盖检验',
      status: 'supported',
      verifiable: true,
      evidence_id: 'E002',
      supersedes_id: 'h-1',
      superseded_by: null,
    },
  ],
  hypothesis_summary: {
    total: 2,
    by_status: { refuted: 1, supported: 1 },
    external_suggestions: 0,
  },
};

function makeApi(fetchImpl) {
  let timer = null;
  let delay = null;
  let cleared = false;
  const api = loadTs('src/v2/api.ts', id => {
    if (id === '../services/apiBase') return { API_BASE: 'http://example.test' };
    if (id === './contract') return contract;
    return failRequire(id);
  }, {
    fetch: fetchImpl,
    AbortController,
    DOMException,
    setTimeout: (fn, ms) => { timer = fn; delay = ms; return 1; },
    clearTimeout: () => { cleared = true; },
  });
  return {
    api,
    timer: () => timer,
    delay: () => delay,
    cleared: () => cleared,
  };
}

(async () => {
  // 空字段/旧服务：新增展示字段必须保持 undefined，而不是伪造为空。
  const old = contract.parseV2Response({
    code: 0,
    message: '分析完成',
    data: {
      status: 'success',
      answer: '旧服务回答 E001 。',
      tool_calls: 1,
      retry_count: 0,
      answer_validation: { ok: true, violations: [] },
      evidence: [{ id: 'E001', tool: 'query_kpi', status: 'success', cited: true }],
      versions: { data_source: 'raw' },
    },
  }, 200);
  assert.equal(old.code, 0);
  assert.equal(old.data.steps, undefined);
  assert.equal(old.data.hypotheses, undefined);
  assert.equal(old.data.initial_violations, undefined);
  assert.equal(old.data.answer_validation.metrics?.checks, undefined);
  assert.equal(presentation.metricFacts(old.data.answer_validation).length, 0);

  const sectionedAnswer = [
    '【研判结论】AP-03 在窗口内属于性能提示，未确诊故障 E003。',
    '【判断依据】AP-01 的 RSRP 为 -92.1 dBm E001；AP-03 的 SINR 为 0.0 dB E002。',
    '【已核查假设】h-1 命题为 AP-03 存在干扰主导，状态 supported E002。',
    '【处理方案与仿真比较】AP-03 共评估 4 个候选方案，排序第一为“新增单载波”，预计吞吐提升 36.0% E004。',
    '【限制说明】仿真方法为经验系数外推，未使用信道模型，不能替代现场验证 E004。',
  ].join('\n');
  const digest = presentation.digestAnswer(sectionedAnswer);
  assert.equal(digest.conclusion, 'AP-03 在窗口内属于性能提示，未确诊故障。');
  assert.equal(digest.planTitle, '处理方案与仿真比较');
  assert.match(digest.plan, /排序第一为“新增单载波”/);
  assert.match(digest.limitations, /经验系数外推/);
  assert.match(digest.basis, /RSRP/);
  assert.match(digest.hypotheses, /h-1/);
  assert.equal(digest.extras.length, 0);
  assert.doesNotMatch(JSON.stringify(digest), /E00\d/);

  const plainDigest = presentation.digestAnswer('第一句。第二句。第三句。');
  assert.equal(plainDigest.conclusion, '第一句。第二句。');
  assert.equal(plainDigest.extras[0].text, '第三句。');

  const nineChecks = [];
  for (const ap of ['AP-01', 'AP-02', 'AP-03']) {
    for (const metric of ['RSRP', 'SINR', 'PRB']) {
      nineChecks.push({
        metric,
        value: metric === 'RSRP' ? '-94.7' : metric === 'SINR' ? '0.0' : '33.4',
        unit: metric === 'RSRP' ? 'dBm' : metric === 'SINR' ? 'dB' : '%',
        ap_ids: [ap],
        references: ['E001'],
        stat: 'mean',
        period: 'current_window',
        sources: [],
        ok: true,
      });
    }
  }
  const nineFacts = presentation.metricFacts({
    ok: true,
    violations: [],
    metrics: { status: 'passed', violations: [], checks: nineChecks },
  });
  const focused = presentation.selectKeyFacts(
    nineFacts,
    [{ hypothesis_id: 'h-1', statement: 'AP-03 存在弱覆盖', status: 'supported', superseded_by: null }],
    'AP-03 性能提示。',
    4,
  );
  assert.equal(focused.primary.length, 3);
  assert.equal(new Set(focused.primary.map(fact => fact.object)).size, 1);
  assert.equal(focused.primary[0].object, 'AP-03');
  assert.equal(focused.rest.length, 6);

  const failed = contract.parseV2Response({
    code: 40901,
    message: '回答未通过校验',
    data: {
      status: 'validation_failed',
      answer: null,
      tool_calls: 2,
      retry_count: 1,
      initial_violations: ['首次引用缺失'],
      answer_validation: {
        ok: false,
        violations: ['校验仍未通过'],
        window: { status: 'passed', violations: [] },
        metrics: { status: 'failed', violations: ['指标数值不符'] },
      },
      evidence: [],
      versions: null,
      steps: [],
      hypotheses: [],
      hypothesis_summary: { total: 0, by_status: {}, external_suggestions: 0 },
    },
  }, 200);
  assert.equal(failed.code, 40901);
  assert.equal(failed.data.answer, null);
  assert.deepEqual(Array.from(failed.data.initial_violations), ['首次引用缺失']);
  assert.equal(presentation.resultStatus(failed).tone, 'error');

  assert.equal(contract.parseV2Response({ detail: [{ msg: 'Field required' }] }, 400).message, 'Field required');
  const wrongBackend = contract.parseV2Response(
    { code: 40001, message: '请求方法不支持', data: null },
    405,
  );
  assert.equal(wrongBackend.code, 405);
  assert.match(wrongBackend.message, /深度分析/);
  assert.doesNotMatch(wrongBackend.message, /v2_main/);
  assert.equal(
    presentation.stripEvidenceRefs('AP-01 弱覆盖（证据编号 E001）。SINR 均值 1.5dB E002。'),
    'AP-01 弱覆盖。SINR 均值 1.5dB。',
  );

  let captured = null;
  const okApi = makeApi(async (url, init) => {
    captured = { url, init };
    return {
      ok: true,
      status: 200,
      json: async () => ({ code: 0, message: '分析完成', data: successData }),
    };
  });
  const ok = await okApi.api.analyzeV2('查一下', '2026-01-03 09:00:00', '2026-01-03 10:00:00');
  assert.equal(captured.url, 'http://example.test/api/v2/agent/chat');
  assert.deepEqual(JSON.parse(captured.init.body), {
    message: '查一下',
    scenario: '校园',
    window_start: '2026-01-03 09:00:00',
    window_end: '2026-01-03 10:00:00',
  });
  assert.ok(!('session_id' in JSON.parse(captured.init.body)));
  assert.ok(!('current_time' in JSON.parse(captured.init.body)));
  assert.equal(okApi.delay(), 240000);
  assert.equal(okApi.cleared(), true);
  assert.equal(ok.code, 0);
  assert.equal(ok.data.steps.length, 2);
  assert.equal(ok.data.hypotheses[0].superseded_by, 'h-2');
  assert.equal(ok.data.hypothesis_summary.total, 2);
  assert.equal(ok.data.initial_violations[0], '首次引用缺失');
  assert.equal(ok.data.evidence[0].versions.data_version, 'data-test');
  assert.equal(ok.data.answer_validation.metrics.checks.length, 2);
  assert.deepEqual(
    Array.from(ok.data.answer_validation.metrics.checks, item => [item.metric, item.value, item.unit]),
    [['RSRP', '-91.3', 'dBm'], ['SINR', '1.5', 'dB']],
  );

  const facts = presentation.metricFacts(ok.data.answer_validation);
  assert.equal(facts.length, 2);
  assert.equal(facts[0].object, '');
  assert.equal(facts[0].detail, '当前窗口 · 均值');
  assert.equal(facts[1].object, 'AP-01');
  assert.equal(facts[1].metric, 'SINR');
  assert.equal(facts[1].unit, 'dB');
  assert.deepEqual(Array.from(presentation.activeHypotheses(ok.data.hypotheses)), [ok.data.hypotheses[1]]);

  const rejectedApi = makeApi(async () => ({
    ok: true,
    status: 200,
    json: async () => ({ code: 40901, message: '回答未通过校验', data: successData }),
  }));
  const rejected = await rejectedApi.api.analyzeV2('校验失败', '2026-01-03 09:00:00', '2026-01-03 10:00:00');
  assert.equal(rejected.code, 40901);
  assert.equal(rejected.data.answer, successData.answer);

  const unavailableApi = makeApi(async () => ({
    ok: false,
    status: 503,
    json: async () => ({ code: 50301, message: '模型服务未启用或未配置密钥', data: null }),
  }));
  const unavailable = await unavailableApi.api.analyzeV2('无模型', '2026-01-03 09:00:00', '2026-01-03 10:00:00');
  assert.equal(unavailable.httpStatus, 503);
  assert.equal(unavailable.code, 50301);
  assert.equal(unavailable.data, null);

  const timeoutApi = makeApi(async (_url, init) => new Promise((_resolve, reject) => {
    init.signal.addEventListener('abort', () => reject(new DOMException('取消', 'AbortError')), { once: true });
  }));
  const timeout = timeoutApi.api.analyzeV2('超时', '2026-01-03 09:00:00', '2026-01-03 10:00:00');
  timeoutApi.timer()();
  await assert.rejects(timeout, error => /超时/.test(error.message));

  console.log('PASS 深度分析请求字段、非零业务码 data、240 秒超时、关键数据与原因字段解析');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});

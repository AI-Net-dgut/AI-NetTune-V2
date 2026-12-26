// 检查独立 V2 请求层：保留非零业务码 data、240 秒预算、请求字段和增量字段解析；
// 同时覆盖预测研判 V2 的快照字段、预测图表序列、预测口径渲染与记录回放。
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
const React = require('react');
const { renderToStaticMarkup } = require('react-dom/server');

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

function loadTsx(relativePath, requireFor, globals = {}) {
  const source = fs.readFileSync(path.resolve(__dirname, '..', relativePath), 'utf8');
  const compiled = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2023,
      jsx: ts.JsxEmit.ReactJSX,
    },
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
const fallback = loadTs('src/v2/fallback.ts', failRequire);
const examples = loadTs('src/v2/examples.ts', failRequire);
const questionIntent = loadTs('src/replay/questionIntent.ts', failRequire);
const forecastCharts = loadTs('src/v2/forecastCharts.ts', id => {
  if (id === '../services/backend') {
    return {
      toEpoch(value) {
        assert.match(value, /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/);
        const epoch = Date.parse(`${value.replace(' ', 'T')}+08:00`);
        if (!Number.isFinite(epoch)) throw new Error('时间值无效');
        return epoch;
      },
    };
  }
  return failRequire(id);
});
const historyModel = loadTs('src/history/historyModel.ts', id => {
  if (id === '../services/userExperience') return { parseGoal: () => null, parseSubject: () => null };
  return failRequire(id);
});
const historyStore = loadTs('src/history/store.ts', id => {
  if (id === './historyModel') return historyModel;
  return failRequire(id);
});
const planCandidates = loadTs('src/v2/planCandidates.ts', failRequire);
const reactRequire = id => {
  if (id === 'react') return React;
  if (id === 'react/jsx-runtime' || id === 'react/jsx-dev-runtime') return require(id);
  return failRequire(id);
};
const replyStub = { ReplyText: ({ text }) => React.createElement('p', null, text) };
const componentRequire = id => {
  if (id === './presentation') return presentation;
  if (id === './contract') return contract;
  if (id === './planCandidates') return planCandidates;
  if (id === '../chat/AnalysisNarrative') return replyStub;
  if (id === '../components/management/PlanDetail.css') return {};
  if (id === './V2Result.css') return {};
  return reactRequire(id);
};
const V2Result = loadTsx('src/v2/V2Result.tsx', componentRequire).default;
const V2Plan = loadTsx('src/v2/V2Plan.tsx', componentRequire).default;
const analysisText = loadTs('src/chat/analysisText.ts', failRequire);
const userExperience = loadTs('src/services/userExperience.ts', failRequire);
const standardComponentRequire = id => {
  if (id === './analysisText') return analysisText;
  if (id === './AnalysisNarrative') return replyStub;
  if (id === '../services/userExperience') return userExperience;
  if (id === './DiagnosisDetail.css' || id === '../v2/V2Result.css') return {};
  return reactRequire(id);
};
const StandardNarrativeResult = loadTsx('src/chat/StandardNarrativeResult.tsx', standardComponentRequire).default;
const chartPaletteStub = {
  dark: false,
  canvas: '#fff',
  softCanvas: '#f7fbff',
  deepCanvas: '#102036',
  axis: {
    axisLine: { lineStyle: { color: '#bfd4ed' } },
    axisTick: { show: false },
    axisLabel: { color: '#47658e', fontSize: 11 },
    splitLine: { lineStyle: { color: '#e8f0fa', width: 1 } },
  },
  axisName: '#617a96',
  markLineLabel: '#607995',
  bandFill: '#d8e7ff',
  gridLine: '#eef3f9',
  tooltip: {
    backgroundColor: 'rgba(255, 255, 255, 0.96)',
    borderColor: '#dbe7f3',
    borderWidth: 1,
    textStyle: { color: '#365478', fontSize: 11, fontFamily: 'sans-serif' },
  },
};
const V2ForecastCharts = loadTsx('src/v2/V2ForecastCharts.tsx', id => {
  if (id === './forecastCharts') return forecastCharts;
  if (id === './V2ForecastCharts.css') return {};
  if (id === '../components/charts/ChartPanel') {
    return {
      __esModule: true,
      default: ({ title, description }) => React.createElement(
        'figure',
        { 'data-forecast-chart': '1' },
        React.createElement('h2', null, title),
        React.createElement('p', null, description),
      ),
    };
  }
  if (id === '../theme/chartPalette') {
    return { useChartPalette: () => chartPaletteStub };
  }
  return reactRequire(id);
}).default;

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
  assert.equal(old.data.presentation, undefined);
  assert.equal(old.data.plans, undefined);
  assert.equal(old.data.charts, undefined);
  assert.equal(old.data.plan_absent_reason, undefined);
  assert.equal(old.data.evidence[0].title, undefined);
  assert.equal(old.data.evidence[0].summary, undefined);
  assert.equal(old.data.evidence[0].targets, undefined);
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

  // 自动降级：深度请求失败时给出精简原因，并明确当前改用指标规则研判。
  assert.equal(fallback.fallbackFromV2Response(ok), null);
  assert.equal(fallback.fallbackFromV2Response(rejected)?.reason, '深度结论未通过数值核对');
  assert.equal(fallback.fallbackFromV2Response(unavailable)?.reason, '深度分析服务未启用');
  assert.equal(fallback.fallbackFromV2Response(unavailable)?.method, '指标规则研判');
  assert.equal(
    fallback.fallbackFromV2Response({
      code: 0,
      message: '',
      data: { status: 'success', presentation: { verdict: { status: 'insufficient_data' } } },
      httpStatus: 200,
    })?.reason,
    '当前窗口未取得可用采样',
  );
  assert.equal(fallback.fallbackFromV2Error('timeout')?.reason, '深度分析超时');
  assert.equal(fallback.fallbackFromV2Error('cancelled'), null);
  assert.equal(fallback.fallbackFromUnavailable('深度分析当前仅支持校园场景').reason, '当前场景暂不支持深度分析');
  assert.equal(
    fallback.fallbackFromForecastResponse({ code: 40903, message: '快照已变化', data: null, httpStatus: 409 })?.reason,
    '预测快照已失效',
  );
  assert.equal(fallback.fallbackFromForecastError('connection')?.method, '规则预测研判');
  assert.doesNotMatch(fallback.FALLBACK_METHOD, /标准分析/);
  assert.doesNotMatch(fallback.FORECAST_FALLBACK_METHOD, /标准分析/);

  // ===== 预测研判 V2：快照上下文、预测图表序列与历史回放 =====
  const forecastChartData = {
    kind: 'forecast_coverage',
    object_type: 'ap',
    object_id: 'AP-03',
    metric: '频谱功率',
    unit: 'dBm',
    window: { start: '2026-01-02 14:12:00', end: '2026-01-02 17:12:00' },
    evidence_ids: ['E001'],
    forecast_window: { start: '2026-01-02 14:12:00', end: '2026-01-02 17:12:00' },
    source: 'spectrum:power',
    series_id: 'forecast-series-AP-03-power',
    threshold: { metric: 'power', value: -95, unit: 'dBm', operator: 'lt', label: '弱覆盖阈值' },
    criterion: { min_ratio: 0.8, min_minutes: 3 },
    has_interval: false,
    related_alert_ids: ['ALT-AP-03-weak'],
    band_count: 50,
    series: {
      history: [
        { time: '2026-01-02 14:10:00', value: -99.1, breach_ratio: 0.2 },
        { time: '2026-01-02 14:12:00', value: -98.8, breach_ratio: 0.25 },
      ],
      predicted: [
        { time: '2026-01-02 14:13:00', value: -98.2, breach_ratio: 0.3 },
        { time: '2026-01-02 14:16:00', value: -97.9, breach_ratio: 0.35 },
      ],
      forecast_window: { start: '2026-01-02 14:12:00', end: '2026-01-02 17:12:00' },
    },
  };
  const forecastResponse = contract.parseV2Response({
    code: 0,
    message: '预测研判完成',
    data: {
      status: 'success',
      answer: 'AP-03 在 14:12 至 17:12 预计有弱覆盖风险。风险等级不代表发生概率，预测结果并非未来实测。',
      tool_calls: 1,
      retry_count: 0,
      answer_validation: { ok: true, violations: [] },
      evidence: [{
        id: 'E001', tool: 'forecast', status: 'success', cited: true,
        title: 'AP-03 预测研判',
        summary: '预测窗口 2026-01-02 14:12:00~2026-01-02 17:12:00：预测窗口内检出 1 条越阈风险。',
        window: { start: '2026-01-02 14:12:00', end: '2026-01-02 17:12:00' },
        data_status: 'ok',
      }],
      presentation: {
        verdict: {
          status: 'performance_warning',
          label: 'AP-03 预计弱覆盖风险',
          target: 'AP-03',
          severity: 'high',
          current_state: 'unknown',
          summary: '预测窗口内检出 1 条越阈风险，最高为高风险：AP-03 弱覆盖风险。',
          confidence_note: '预警等级由历史趋势外推和越阈判据得到，不代表风险发生概率；预测结果不是未来实测。',
        },
        facts: [{
          id: 'F001',
          object_type: 'ap',
          object_id: 'AP-03',
          metric: '频谱功率',
          label: 'AP-03 预测最低频谱功率',
          value: -99.5,
          unit: 'dBm',
          stat: 'min',
          period: 'forecast_window',
          window: { start: '2026-01-02 14:12:00', end: '2026-01-02 17:12:00' },
          threshold: { value: -95, operator: 'lt', label: '弱覆盖阈值' },
          assessment: 'critical',
          sample_count: 120,
          evidence_ids: ['E001'],
          source_tool: 'forecast',
        }],
        causes: [],
        limitations: [
          '预测结果基于基准时刻前的历史频谱与网络指标外推，不是未来实测。',
          '频谱未来帧未提供统计置信区间，不能据此给出风险发生概率。',
        ],
        recommendations: [],
        data_quality: {
          requested_window: { start: '2026-01-02 14:12:00', end: '2026-01-02 17:12:00' },
          effective_window: { start: '2026-01-02 13:12:00', end: '2026-01-02 14:12:00' },
          data_status: 'ok',
          range_notice: '',
          sample_count: 120,
        },
        coverage: {
          checked: [{ key: 'forecast', label: '预测研判' }],
          not_checked: [],
        },
      },
      plans: [{
        id: 'forecast-plan-1',
        name: '调整 AP-03 发射功率',
        target_ap: 'AP-03',
        parameters: [{ name: '发射功率', current: 33, suggested: 36, unit: 'dBm' }],
        effects: [{ metric: 'RSRP', before: -102.1, after: -96.4, unit: 'dBm', delta: 5.7 }],
        rationale: '改善弱覆盖',
        prerequisites: ['确认现场遮挡'],
        risks: ['可能影响相邻区域'],
        source: 'forecast',
        evidence_ids: ['E001'],
      }],
      plan_absent_reason: '',
      charts: [forecastChartData],
    },
  }, 200);
  const parsedForecastChart = forecastResponse.data.charts[0];
  assert.equal(parsedForecastChart.series.history.length, 2);
  assert.equal(parsedForecastChart.series.predicted.length, 2);
  assert.equal(parsedForecastChart.forecast_window.end, '2026-01-02 17:12:00');
  assert.equal(parsedForecastChart.source, 'spectrum:power');
  assert.equal(parsedForecastChart.threshold.value, -95);
  assert.equal(parsedForecastChart.criterion.min_ratio, 0.8);
  assert.equal(parsedForecastChart.has_interval, false);
  assert.equal(parsedForecastChart.band_count, 50);
  assert.equal(parsedForecastChart.related_alert_ids[0], 'ALT-AP-03-weak');
  assert.equal(presentation.presentationFacts(forecastResponse.data.presentation)[0].detail, '预测窗口 · 最小值 · 样本 120');

  const parsedForecastSeries = forecastCharts.forecastSeries(parsedForecastChart);
  assert.equal(parsedForecastSeries.predicted.length, 2);
  assert.equal(parsedForecastSeries.forecastWindow.start, '2026-01-02 14:12:00');
  const forecastOption = forecastCharts.forecastChartOption(parsedForecastChart, parsedForecastSeries, chartPaletteStub);
  const forecastLine = forecastOption.series.find(item => item.name === '历史实测');
  const predictedLine = forecastOption.series.find(item => item.name === '未来预测');
  assert.equal(forecastLine.data.length, 2);
  assert.equal(predictedLine.data.length, 3);
  assert.equal(predictedLine.lineStyle.type, 'dashed');
  assert.equal(forecastLine.markLine.data.length, 2);
  const forecastEpoch = value => Date.parse(`${value.replace(' ', 'T')}+08:00`);
  assert.equal(forecastOption.xAxis.min, forecastEpoch('2026-01-02 14:10:00'));
  assert.equal(forecastOption.xAxis.max, forecastEpoch('2026-01-02 17:12:00'));
  assert.equal(forecastCharts.forecastSeries({ ...parsedForecastChart, series: { history: forecastChartData.series.history, predicted: [] } }), null);

  const intervalChart = {
    ...parsedForecastChart,
    kind: 'forecast_trend',
    metric: 'SINR',
    unit: 'dB',
    source: 'impact',
    threshold: null,
    series: {
      history: [{ time: '2026-01-02 14:12:00', value: 2.1 }],
      predicted: [{ time: '2026-01-02 14:16:00', value: 1.5, lower: 0.9, upper: 2.2 }],
    },
  };
  const intervalOption = forecastCharts.forecastChartOption(
    intervalChart,
    forecastCharts.forecastSeries(intervalChart),
    chartPaletteStub,
  );
  assert.ok(intervalOption.series.some(item => item.name === '预测区间'));
  assert.ok(intervalOption.series.some(item => item.name === '未来预测'));

  const forecastChartMarkup = renderToStaticMarkup(React.createElement(V2ForecastCharts, {
    charts: forecastResponse.data.charts,
  }));
  assert.match(forecastChartMarkup, /AP-03 · 频谱功率/);
  assert.match(forecastChartMarkup, /实线为历史实测，虚线为未来预测/);
  assert.match(forecastChartMarkup, /弱覆盖阈值 -95 dBm/);
  assert.match(forecastChartMarkup, /关联 1 项预测风险/);
  assert.equal((forecastChartMarkup.match(/data-forecast-chart/g) || []).length, 1);
  const chartWithoutSeriesMarkup = renderToStaticMarkup(React.createElement(V2ForecastCharts, {
    charts: [{ ...forecastChartData, series: undefined }],
  }));
  assert.match(chartWithoutSeriesMarkup, /缺少可绘制的预测序列，未用历史实测图替代/);
  assert.equal(renderToStaticMarkup(React.createElement(V2ForecastCharts, { charts: [] })), '');

  const forecastResultMarkup = renderToStaticMarkup(React.createElement(V2Result, {
    result: forecastResponse,
    variant: 'forecast',
  }));
  assert.match(forecastResultMarkup, /预测研判结论/);
  assert.match(forecastResultMarkup, /AI 预测研判 · 预测依据已核对/);
  assert.match(forecastResultMarkup, /预测最低频谱功率/);
  assert.match(forecastResultMarkup, /预测窗口 · 最小值 · 样本 120/);
  assert.match(forecastResultMarkup, /预测口径与限制/);
  assert.match(forecastResultMarkup, /预测结果基于基准时刻前的历史频谱与网络指标外推，不是未来实测。/);
  assert.match(forecastResultMarkup, /以上为预测口径与限制说明，不代表未来实测结果。/);
  assert.doesNotMatch(forecastResultMarkup, /基于当前窗口证据的判断/);
  assert.doesNotMatch(forecastResultMarkup, /E001/);

  const forecastPlanMarkup = renderToStaticMarkup(React.createElement(V2Plan, {
    view: {
      pending: false,
      error: '',
      result: forecastResponse,
      question: '预测窗口内有哪些风险和方案？',
      window: null,
      requestId: 11,
    },
    variant: 'forecast',
  }));
  assert.match(forecastPlanMarkup, /候选方案/);
  assert.match(forecastPlanMarkup, /调整 AP-03 发射功率/);
  assert.match(forecastPlanMarkup, /效果按历史基线仿真估算，不是未来实测/);
  assert.doesNotMatch(forecastPlanMarkup, /预测口径与限制/);
  assert.doesNotMatch(forecastPlanMarkup, /预测结果基于基准时刻前的历史频谱与网络指标外推，不是未来实测。/);

  let forecastCaptured = null;
  const forecastApi = makeApi(async (url, init) => {
    forecastCaptured = { url, init };
    return {
      ok: true,
      status: 200,
      json: async () => ({ code: 0, message: '预测研判完成', data: forecastResponse.data }),
    };
  });
  const forecastOk = await forecastApi.api.analyzeV2Forecast({
    message: '预测窗口内有哪些风险和方案？',
    scenario: '校园',
    forecastId: 'forecast-1',
    alertId: 'ALT-AP-03-weak',
    targetWindow: { start: '2026-01-02 15:00:00', end: '2026-01-02 16:00:00' },
  });
  assert.equal(forecastCaptured.url, 'http://example.test/api/v2/agent/forecast/chat');
  assert.deepEqual(JSON.parse(forecastCaptured.init.body), {
    message: '预测窗口内有哪些风险和方案？',
    scenario: '校园',
    forecast_id: 'forecast-1',
    include_debug: false,
    alert_id: 'ALT-AP-03-weak',
    target_window: { start: '2026-01-02 15:00:00', end: '2026-01-02 16:00:00' },
  });
  assert.equal(forecastOk.code, 0);
  assert.equal(forecastOk.data.presentation.verdict.label, 'AP-03 预计弱覆盖风险');
  assert.equal(forecastApi.delay(), 240000);
  await assert.rejects(
    forecastApi.api.analyzeV2Forecast({ message: '缺快照', forecastId: ' \t ' }),
    error => /快照编号/.test(error.message),
  );

  const staleForecastApi = makeApi(async () => ({
    ok: false,
    status: 409,
    json: async () => ({
      code: 40903,
      message: '预测快照不存在或已失效，请重新预览',
      data: { status: 'error', answer: null },
    }),
  }));
  const staleForecast = await staleForecastApi.api.analyzeV2Forecast({
    message: '继续研判',
    forecastId: 'gone',
  });
  assert.equal(staleForecast.httpStatus, 409);
  assert.equal(staleForecast.code, 40903);
  assert.match(staleForecast.message, /重新预览/);

  const forecastRecord = {
    id: 'v2-forecast-history-1',
    kind: 'forecast-analysis',
    mode: 'v2',
    question: '预测窗口内有哪些风险和方案？',
    createdAt: '2026-12-23T00:00:00.000Z',
    analysisTime: '2026-01-02 14:12:00',
    scope: { scenario: '校园', start: '2026-01-02 13:12:00', end: '2026-01-02 14:12:00' },
    status: 'completed',
    payload: {
      v2: true,
      response: forecastResponse,
      forecast: {
        forecastId: 'forecast-1',
        baseTime: '2026-01-02 14:12:00',
        forecast: { start: '2026-01-02 14:12:00', end: '2026-01-02 17:12:00' },
        targetWindow: null,
        alertId: 'ALT-AP-03-weak',
      },
    },
  };
  assert.equal(historyModel.isV2Record(forecastRecord), true);
  assert.equal(historyModel.isV2ForecastRecord(forecastRecord), true);
  assert.equal(historyModel.isV2ForecastRecord({ kind: 'forecast-analysis', mode: undefined, payload: {} }), false);
  const compactForecast = historyStore.compactPayload('forecast-analysis', forecastRecord.payload);
  assert.equal(compactForecast.v2, true);
  assert.equal(compactForecast.response.data.presentation.verdict.label, 'AP-03 预计弱覆盖风险');
  assert.equal(compactForecast.response.data.charts[0].series.predicted.length, 2);
  assert.equal(compactForecast.forecast.forecastId, 'forecast-1');
  assert.equal(historyModel.v2RecordResponse(forecastRecord).data.charts[0].kind, 'forecast_coverage');
  const forecastSearch = historyModel.searchable({ record: forecastRecord, members: [] });
  assert.match(forecastSearch, /ap-03 预计弱覆盖风险/);
  assert.match(forecastSearch, /频谱功率/);
  assert.match(forecastSearch, /调整 ap-03 发射功率/);

  const futureExample = examples.V2_EXAMPLES.find(example => questionIntent.needsFutureForecast(example.question));
  assert.ok(futureExample, 'V2 示例应包含未来问题，便于从输入框进入预测预览');
  assert.match(futureExample.question, /未来\s*120\s*分钟/);

  const presentationResponse = contract.parseV2Response({
    code: 0,
    message: '分析完成',
    data: {
      ...successData,
      answer: [
        '【研判结论】AP-01 弱覆盖，根因尚未确认 E001。',
        '【判断依据】RSRP 均值 -102.1 dBm E001。',
        '【处理方案与仿真比较】建议核查天线倾角 E001。',
      ].join('\n'),
      presentation: {
        verdict: {
          status: 'fault',
          label: 'AP-01 弱覆盖异常',
          target: 'AP-01',
          severity: 'high',
          current_state: 'fault_active',
          summary: '当前窗口 AP-01 存在弱覆盖，根因尚未确认',
          confidence_note: '基于当前窗口 KPI 与弱覆盖检验，尚未核对现场配置',
        },
        facts: [
          {
            id: 'F001',
            object_type: 'ap',
            object_id: 'AP-01',
            metric: 'RSRP',
            label: 'RSRP 均值',
            value: -102.1,
            unit: 'dBm',
            stat: 'mean',
            period: 'current_window',
            window: { start: '2026-01-03 09:00:00', end: '2026-01-03 10:00:00' },
            threshold: { value: -100, operator: 'lt', label: '弱覆盖阈值' },
            assessment: 'warning',
            sample_count: 240,
            evidence_ids: ['E001'],
            source_tool: 'fault_diagnosis',
          },
        ],
        causes: [
          {
            statement: 'AP-01 存在弱覆盖',
            status: 'supported',
            rationale: 'RSRP 均值低于阈值，且弱覆盖采样占比达到 63%',
            supporting_evidence_ids: ['E001'],
            against_evidence_ids: [],
            limitations: ['尚未核对天线倾角与现场遮挡'],
          },
        ],
        limitations: ['本次未核查现场配置与外部干扰', '支持/反驳是当前窗口证据下的判断，不等同于确认根因'],
        recommendations: [
          {
            title: '核查 AP-01 天线倾角与发射功率',
            detail: '先确认现场状态再决定是否调整',
            targets: ['AP-01'],
            expected_effect: '改善弱覆盖',
            risk: '可能影响相邻区域覆盖',
            evidence_ids: ['E001'],
            plan_id: 'plan-001',
          },
        ],
        data_quality: {
          requested_window: { start: '2026-01-03 09:00:00', end: '2026-01-03 10:00:00' },
          effective_window: { start: '2026-01-03 09:00:00', end: '2026-01-03 10:00:00' },
          data_status: 'clipped',
          range_notice: '部分数据超出数据范围，已按有效范围裁剪',
          sample_count: 240,
        },
        coverage: {
          checked: [{ key: 'fault_diagnosis', label: '故障研判' }],
          not_checked: [{ key: 'site_config', label: '现场配置' }],
        },
      },
    },
  }, 200);
  const parsedPresentation = presentationResponse.data.presentation;
  assert.equal(parsedPresentation.verdict.label, 'AP-01 弱覆盖异常');
  assert.equal(parsedPresentation.verdict.current_state, 'fault_active');
  assert.equal(parsedPresentation.facts[0].value, '-102.1');
  assert.equal(parsedPresentation.facts[0].threshold.value, '-100');
  assert.equal(parsedPresentation.facts[0].sample_count, 240);
  assert.equal(parsedPresentation.facts[0].evidence_ids[0], 'E001');
  assert.equal(parsedPresentation.causes[0].limitations[0], '尚未核对天线倾角与现场遮挡');
  assert.equal(parsedPresentation.coverage.not_checked[0].key, 'site_config');

  const structuredFacts = presentation.presentationFacts(parsedPresentation);
  assert.equal(structuredFacts.length, 1);
  assert.equal(structuredFacts[0].object, 'AP-01');
  assert.equal(structuredFacts[0].metric, 'RSRP 均值');
  assert.equal(structuredFacts[0].value, '-102.1');
  assert.equal(structuredFacts[0].detail, '当前窗口 · 均值 · 样本 240');
  assert.equal(structuredFacts[0].threshold, '弱覆盖阈值 < -100 dBm');
  assert.equal(presentation.assessmentLabel(structuredFacts[0].assessment), '需关注');
  assert.equal(presentation.verdictTone('fault', 'high'), 'error');
  assert.equal(presentation.causeStatusLabel('candidate'), '待核查');
  assert.equal(presentation.dataQualityLabel('clipped'), '时间窗口已裁剪');

  const partialPresentation = contract.parseV2Response({
    code: 0,
    message: '分析完成',
    data: {
      ...successData,
      presentation: {
        verdict: {},
        facts: [{ id: 'F001', label: '只有标签' }, null, { value: 5, metric: 'RSRP' }],
        causes: [{ statement: '' }, 'bad'],
        limitations: ['限制'],
      },
    },
  }, 200);
  assert.equal(partialPresentation.data.presentation.verdict, undefined);
  assert.equal(partialPresentation.data.presentation.facts.length, 2);
  assert.equal(partialPresentation.data.presentation.causes.length, 0);
  assert.deepEqual(Array.from(partialPresentation.data.presentation.limitations), ['限制']);

  const structuredMarkup = renderToStaticMarkup(React.createElement(V2Result, {
    result: presentationResponse,
  }));
  assert.match(structuredMarkup, /AP-01 弱覆盖异常/);
  assert.match(structuredMarkup, /当前窗口 AP-01 存在弱覆盖，根因尚未确认/);
  assert.match(structuredMarkup, /当前仍在故障/);
  assert.match(structuredMarkup, /严重程度：高/);
  assert.match(structuredMarkup, /RSRP 均值/);
  assert.match(structuredMarkup, /弱覆盖阈值 &lt; -100 dBm/);
  assert.match(structuredMarkup, /需关注/);
  assert.match(structuredMarkup, /样本 240/);
  assert.match(structuredMarkup, /RSRP 均值低于阈值，且弱覆盖采样占比达到 63%/);
  assert.doesNotMatch(structuredMarkup, /尚未核对天线倾角与现场遮挡/);
  assert.doesNotMatch(structuredMarkup, /本次未核查现场配置与外部干扰/);
  assert.match(structuredMarkup, /尚未核对现场配置/);
  assert.match(structuredMarkup, /时间窗口已裁剪/);
  assert.match(structuredMarkup, /本次核查范围/);
  assert.match(structuredMarkup, /自动修订后核对/);
  assert.match(structuredMarkup, /class="ain-v2-facts-frame"/);
  assert.doesNotMatch(structuredMarkup, /E001/);

  const performanceResponse = structuredClone(presentationResponse);
  performanceResponse.data.presentation.verdict = {
    ...performanceResponse.data.presentation.verdict,
    status: 'performance_warning',
    label: 'AP-01 性能提示',
    severity: 'low',
    current_state: 'normal',
    summary: 'AP-01 部分采样指标偏低，但未达到故障判据',
    confidence_note: '当前窗口未达到故障判据',
  };
  const performanceMarkup = renderToStaticMarkup(React.createElement(V2Result, {
    result: performanceResponse,
  }));
  assert.match(performanceMarkup, /AP-01 性能提示/);
  assert.doesNotMatch(performanceMarkup, />性能提示</);

  const fallbackMarkup = renderToStaticMarkup(React.createElement(V2Result, {
    result: ok,
  }));
  assert.equal(ok.data.presentation, undefined);
  assert.match(fallbackMarkup, /AP-01 弱覆盖/);
  assert.match(fallbackMarkup, /数值已核对/);
  assert.match(fallbackMarkup, /证据支持/);
  assert.doesNotMatch(fallbackMarkup, /AP-01 弱覆盖异常/);

  const failedMarkup = renderToStaticMarkup(React.createElement(V2Result, {
    result: rejected,
  }));
  assert.match(failedMarkup, /已隐藏回答/);
  assert.doesNotMatch(failedMarkup, /切换到标准分析/);
  assert.doesNotMatch(failedMarkup, /AP-01 弱覆盖/);

  const noHypotheses = contract.parseV2Response({
    code: 0,
    message: '分析完成',
    data: {
      ...successData,
      answer: 'AP-01 弱覆盖。',
      hypotheses: [],
      answer_validation: { ok: true, violations: [] },
    },
  }, 200);
  const noHypothesesMarkup = renderToStaticMarkup(React.createElement(V2Result, {
    result: noHypotheses,
  }));
  assert.match(noHypothesesMarkup, /AP-01 弱覆盖/);
  assert.doesNotMatch(noHypothesesMarkup, /原因判断与限制/);
  assert.doesNotMatch(noHypothesesMarkup, /关键数据/);

  const planMarkup = renderToStaticMarkup(React.createElement(V2Plan, {
    view: {
      pending: false,
      error: '',
      result: presentationResponse,
      question: '分析 AP-01',
      window: null,
      requestId: 1,
    },
  }));
  assert.match(planMarkup, /核查 AP-01 天线倾角与发射功率/);
  assert.match(planMarkup, /先确认现场状态再决定是否调整/);
  assert.match(planMarkup, /预计效果/);
  assert.match(planMarkup, /可能影响相邻区域覆盖/);
  assert.doesNotMatch(planMarkup, /本次未核查现场配置与外部干扰/);

  const absentPlan = contract.parseV2Response({
    code: 0,
    message: '分析完成',
    data: {
      ...successData,
      presentation: {
        verdict: { status: 'insufficient_data', label: '证据不足' },
        recommendations: [],
        plan_absent_reason: '本次未达到可执行方案条件',
      },
    },
  }, 200);
  const absentPlanMarkup = renderToStaticMarkup(React.createElement(V2Plan, {
    view: {
      pending: false,
      error: '',
      result: absentPlan,
      question: '分析 AP-01',
      window: null,
      requestId: 2,
    },
  }));
  assert.match(absentPlanMarkup, /本次未达到可执行方案条件/);

  const legacyPlanResponse = contract.parseV2Response({
    code: 0,
    message: '分析完成',
    data: { ...successData, answer: sectionedAnswer },
  }, 200);
  const legacyPlanMarkup = renderToStaticMarkup(React.createElement(V2Plan, {
    view: {
      pending: false,
      error: '',
      result: legacyPlanResponse,
      question: '分析 AP-03',
      window: null,
      requestId: 3,
    },
  }));
  assert.match(legacyPlanMarkup, /处理方案与仿真比较/);
  assert.match(legacyPlanMarkup, /新增单载波/);

  const insufficientResponse = contract.parseV2Response({
    code: 0,
    message: '数据不足',
    data: {
      status: 'success',
      answer: '所选窗口内没有可用采样，请调整时间或查询对象。',
      tool_calls: 1,
      retry_count: 0,
      presentation: {
        verdict: {
          status: 'insufficient_data', label: '数据不足', target: null, severity: 'unknown',
          current_state: 'unknown', summary: '所选窗口内没有可用采样，请调整时间或查询对象。',
          confidence_note: '现有数据不足以判断网络是否正常。',
        },
        facts: [], causes: [], limitations: ['所选窗口内没有可用采样，请调整时间或查询对象。'],
        recommendations: [],
        data_quality: {
          requested_window: { start: '2025-12-01 09:00:00', end: '2025-12-01 10:00:00' },
          effective_window: null, data_status: 'no_data', range_notice: '', sample_count: 0,
        },
        coverage: { checked: [{ key: 'query_kpi', label: '网络指标查询' }], not_checked: [] },
      },
      plans: [], plan_absent_reason: '数据不足，未生成方案。', charts: [],
      // include_debug 默认响应只保留 ok；数据不足的“未核对”不能再依赖 metrics.status。
      answer_validation: { ok: true, violations: [] },
      evidence: [{ id: 'E001', tool: 'query_kpi', status: 'success', cited: false }],
      versions: null, steps: [], hypotheses: [],
      hypothesis_summary: { total: 0, by_status: {}, external_suggestions: 0 },
    },
  }, 200);
  assert.equal(insufficientResponse.data.presentation.verdict.status, 'insufficient_data');
  assert.equal(insufficientResponse.data.presentation.verdict.target, '');
  assert.deepEqual(Array.from(insufficientResponse.data.plans), []);
  assert.deepEqual(Array.from(insufficientResponse.data.charts), []);
  assert.equal(insufficientResponse.data.plan_absent_reason, '数据不足，未生成方案。');
  const insufficientStatus = presentation.resultStatus(insufficientResponse);
  assert.equal(insufficientStatus.label, '证据不足');
  assert.equal(insufficientStatus.tone, 'warning');

  const insufficientMarkup = renderToStaticMarkup(React.createElement(V2Result, {
    result: insufficientResponse,
  }));
  assert.match(insufficientMarkup, /数据不足/);
  assert.match(insufficientMarkup, /所选窗口内没有可用采样，请调整时间或查询对象。/);
  assert.match(insufficientMarkup, /当前范围无数据/);
  assert.match(insufficientMarkup, /本次核查范围/);
  assert.doesNotMatch(insufficientMarkup, /已核对/);
  assert.doesNotMatch(insufficientMarkup, /本次分析未返回可展示的结论/);
  assert.doesNotMatch(insufficientMarkup, /AP-01/);

  const insufficientPlanMarkup = renderToStaticMarkup(React.createElement(V2Plan, {
    view: {
      pending: false,
      error: '',
      result: insufficientResponse,
      question: '查询',
      window: null,
      requestId: 7,
    },
  }));
  assert.match(insufficientPlanMarkup, /数据不足，未生成方案。/);

  // include_debug 默认响应：不再包含 metrics.checks、hypotheses、steps、versions 等调试字段。
  const leanSuccess = contract.parseV2Response({
    code: 0,
    message: '分析完成',
    data: {
      status: 'success',
      answer: presentationResponse.data.answer,
      retry_count: 1,
      answer_validation: { ok: true, violations: [] },
      evidence: [{
        id: 'E001', tool: 'fault_diagnosis', status: 'success', cited: true,
        title: 'AP-01 当前窗口故障研判',
        summary: 'RSRP 均值 -102.1 dBm，弱覆盖采样占比 63%。',
      }],
      presentation: presentationResponse.data.presentation,
      plans: [],
      plan_absent_reason: '',
      charts: [],
    },
  }, 200);
  assert.equal(leanSuccess.data.answer_validation.metrics, undefined);
  assert.equal(leanSuccess.data.hypotheses, undefined);
  assert.equal(leanSuccess.data.steps, undefined);
  const leanMarkup = renderToStaticMarkup(React.createElement(V2Result, {
    result: leanSuccess,
  }));
  assert.match(leanMarkup, /AP-01 弱覆盖异常/);
  assert.match(leanMarkup, /自动修订后核对/);
  assert.match(leanMarkup, /RSRP 均值低于阈值，且弱覆盖采样占比达到 63%/);
  assert.match(leanMarkup, /查看证据来源（1）/);
  assert.match(leanMarkup, /AP-01 当前窗口故障研判/);
  assert.doesNotMatch(leanMarkup, /E001/);

  const fieldResponse = contract.parseV2Response({
    code: 0,
    message: '分析完成',
    data: {
      ...successData,
      evidence: [{
        id: 'E001', tool: 'fault_diagnosis', status: 'success', cited: true,
        versions: { data_source: 'raw' },
        title: 'AP-01 当前窗口故障研判',
        summary: 'RSRP 均值 -102.1 dBm，弱覆盖采样占比 63%，判定覆盖故障（中等）',
        window: { start: '2026-01-03 09:00:00', end: '2026-01-03 10:00:00' },
        data_status: 'ok',
        targets: [{ object_type: 'ap', object_id: 'AP-01', metric: 'RSRP' }],
      }],
      plans: [{
        id: 'plan-001', name: '调整 AP-01 倾角', target_ap: 'AP-01',
        parameters: [{ name: '倾角', current: 8, suggested: 14, unit: '度' }],
        effects: [{ metric: 'RSRP', before: -102.1, after: -96.4, unit: 'dBm', delta: 5.7 }],
        rationale: '改善弱覆盖', prerequisites: ['确认现场遮挡'], risks: ['可能影响相邻区域'],
        evidence_ids: ['E002'], source: 'simulate_plan_candidates',
      }],
      charts: [{
        kind: 'trend', object_type: 'ap', object_id: 'AP-01', metric: 'RSRP',
        window: { start: '2026-01-03 09:00:00', end: '2026-01-03 10:00:00' },
        evidence_ids: ['E001'],
      }],
      plan_absent_reason: '',
    },
  }, 200);
  const parsedFields = fieldResponse.data;
  assert.equal(parsedFields.evidence[0].title, 'AP-01 当前窗口故障研判');
  assert.equal(parsedFields.evidence[0].summary, 'RSRP 均值 -102.1 dBm，弱覆盖采样占比 63%，判定覆盖故障（中等）');
  assert.equal(parsedFields.evidence[0].targets[0].object_id, 'AP-01');
  assert.equal(parsedFields.evidence[0].window.end, '2026-01-03 10:00:00');
  assert.equal(parsedFields.evidence[0].data_status, 'ok');
  assert.equal(parsedFields.plans.length, 1);
  assert.equal(parsedFields.plans[0].name, '调整 AP-01 倾角');
  assert.equal(parsedFields.plans[0].parameters[0].current, '8');
  assert.equal(parsedFields.plans[0].parameters[0].suggested, '14');
  assert.equal(parsedFields.plans[0].effects[0].before, '-102.1');
  assert.equal(parsedFields.plans[0].effects[0].delta, '5.7');
  assert.equal(parsedFields.charts.length, 1);
  assert.equal(parsedFields.charts[0].kind, 'trend');
  assert.equal(parsedFields.charts[0].window?.start, '2026-01-03 09:00:00');
  assert.equal(parsedFields.plan_absent_reason, '');

  const readableMarkup = renderToStaticMarkup(React.createElement(V2Result, {
    result: fieldResponse,
  }));
  assert.match(readableMarkup, /查看证据来源（1）/);
  assert.match(readableMarkup, /AP-01 当前窗口故障研判/);
  assert.match(readableMarkup, /RSRP 均值 -102\.1 dBm/);
  assert.match(readableMarkup, /对象：AP-01 RSRP/);
  assert.doesNotMatch(readableMarkup, /E001/);

  const planCandidateMarkup = renderToStaticMarkup(React.createElement(V2Plan, {
    view: {
      pending: false,
      error: '',
      result: fieldResponse,
      question: '分析 AP-01',
      window: null,
      requestId: 8,
    },
  }));
  assert.match(planCandidateMarkup, /候选方案/);
  assert.match(planCandidateMarkup, /调整 AP-01 倾角/);
  assert.match(planCandidateMarkup, /倾角：8 度 → 14 度/);
  assert.match(planCandidateMarkup, /RSRP：-102\.1 dBm → -96\.4 dBm（变化 5\.7 dBm）/);
  assert.match(planCandidateMarkup, /确认现场遮挡/);
  assert.match(planCandidateMarkup, /可能影响相邻区域/);
  assert.doesNotMatch(planCandidateMarkup, /切换到标准分析/);
  assert.doesNotMatch(planCandidateMarkup, /参数调整与仿真交互请使用标准分析/);

  const multiPlanResponse = contract.parseV2Response({
    code: 0,
    message: '分析完成',
    data: {
      ...successData,
      plans: [
        {
          id: 'plan-001', name: '调整倾角', target_ap: 'AP-01',
          parameters: [{ name: '倾角', current: 8, suggested: 14, unit: '度' }],
          effects: [{ metric: 'RSRP', before: -102.1, after: -96.4, unit: 'dBm', delta: 5.7 }],
        },
        {
          id: 'plan-002', name: '调整发射功率', target_ap: 'AP-01',
          parameters: [{ name: '发射功率', current: 33, suggested: 36, unit: 'dBm' }],
          effects: [{ metric: 'RSRP', before: -102.1, after: -99.1, unit: 'dBm', delta: 3 }],
        },
      ],
      plan_absent_reason: '',
    },
  }, 200);
  const multiPlanMarkup = renderToStaticMarkup(React.createElement(V2Plan, {
    view: {
      pending: false,
      error: '',
      result: multiPlanResponse,
      question: '分析 AP-01',
      window: null,
      requestId: 9,
    },
  }));
  assert.match(multiPlanMarkup, /切换方案/);
  assert.match(multiPlanMarkup, /调整发射功率/);
  assert.match(multiPlanMarkup, /倾角：8 度 → 14 度/);
  assert.match(multiPlanMarkup, /aria-pressed="true"/);
  assert.doesNotMatch(multiPlanMarkup, /发射功率：33 dBm → 36 dBm/);

  const enumPlanResponse = contract.parseV2Response({
    code: 0,
    message: '分析完成',
    data: {
      ...successData,
      plans: [{
        id: 'plan-capacity',
        name: '新增载波扩容',
        target_ap: 'AP-01',
        parameters: [{ name: '扩容载波', current: 'none', suggested: 'one_carrier', unit: '' }],
        effects: [{ metric: '吞吐量', before: 33.02, after: 44.91, unit: 'Mbps', delta: 11.89 }],
      }],
      plan_absent_reason: '',
    },
  }, 200);
  const enumPlanMarkup = renderToStaticMarkup(React.createElement(V2Plan, {
    view: {
      pending: false,
      error: '',
      result: enumPlanResponse,
      question: '分析 AP-01',
      window: null,
      requestId: 10,
    },
  }));
  assert.match(enumPlanMarkup, /扩容载波：不扩容 → 新增 1 个载波/);
  assert.doesNotMatch(enumPlanMarkup, /one_carrier|：none/);

  const bridgeCandidate = {
    id: 'bridge-1', name: '新增载波扩容', target_ap: 'AP-01',
    parameters: [{ name: '扩容载波', current: 'none', suggested: 'one_carrier', unit: '' }],
  };
  const bridgeStandard = {
    id: 'PLAN-capacity', name: '新增载波扩容', objectIds: ['AP-01'],
    parameters: [{ id: 'capacity', currentValue: 'none', suggestedValue: 'one_carrier' }],
  };
  assert.equal(planCandidates.standardPlansForCandidates([bridgeCandidate], [bridgeStandard])?.[0], bridgeStandard);
  assert.equal(planCandidates.standardPlansForCandidates([bridgeCandidate], [{ ...bridgeStandard, name: '其他方案' }]), null);
  assert.equal(planCandidates.standardPlansForCandidates([bridgeCandidate], [{
    ...bridgeStandard,
    parameters: [{ id: 'capacity', currentValue: 'none', suggestedValue: 'two_carriers' }],
  }]), null);

  const tiltCandidate = {
    id: 'bridge-2', name: '下调天线下倾角', target_ap: 'AP-02',
    parameters: [{ name: '天线下倾角', current: 8, suggested: 5, unit: '°' }],
  };
  const tiltStandard = {
    id: 'PLAN-tilt', name: '下调天线下倾角', objectIds: ['AP-02'],
    parameters: [{ id: 'tilt', currentValue: 8, suggestedValue: 5 }],
  };
  assert.equal(planCandidates.standardPlansForCandidates([tiltCandidate], [tiltStandard])?.[0], tiltStandard);

  const historyResponse = {
    ...presentationResponse,
    data: {
      ...fieldResponse.data,
      presentation: presentationResponse.data.presentation,
    },
  };
  const v2Record = {
    id: 'v2-history-1', kind: 'analysis', mode: 'v2', question: '分析 AP-01 弱覆盖',
    createdAt: '2026-12-21T22:00:00.000Z', analysisTime: '2026-01-03 10:00:00',
    scope: { scenario: '校园', start: '2026-01-03 09:00:00', end: '2026-01-03 10:00:00' },
    status: 'completed',
    payload: { v2: true, response: historyResponse },
  };
  assert.equal(historyModel.isV2Record(v2Record), true);
  assert.equal(historyModel.isV2Record({ kind: 'analysis', mode: 'analysis', payload: {} }), false);
  const storedHistory = historyStore.compactPayload('analysis', { v2: true, response: historyResponse });
  assert.equal(storedHistory.v2, true);
  assert.equal(storedHistory.response.data.presentation.verdict.label, 'AP-01 弱覆盖异常');
  const pendingHistory = historyStore.compactPayload('analysis', { v2: true });
  assert.equal(pendingHistory.v2, true);
  assert.equal(pendingHistory.response, undefined);
  const failedHistory = historyStore.compactPayload('analysis', { v2: true, error: '深度分析超时' });
  assert.equal(failedHistory.error, '深度分析超时');
  assert.equal(historyModel.v2RecordResponse(v2Record).data.presentation.verdict.label, 'AP-01 弱覆盖异常');
  assert.equal(historyModel.v2RecordResponse({ ...v2Record, payload: { v2: true } }), null);
  const historySearch = historyModel.searchable({ record: v2Record, members: [] });
  assert.match(historySearch, /ap-01 弱覆盖/);
  assert.match(historySearch, /rsrp 均值/);
  assert.match(historySearch, /调整 ap-01 倾角/);

  // 标准链路回退的主结果也使用 V2 卡片层级，不再回落到单独的“AI 回答”长卡片。
  const standardMarkup = renderToStaticMarkup(React.createElement(StandardNarrativeResult, {
    result: {
      reply: '整窗体验未达目标。',
      answerLlm: [
        '【结论】整窗体验未达目标。',
        '【依据】SINR<5 dB 的有效采样越阈占比偏高。',
        '【方案】优先评估下调天线下倾角。',
        '预计效果：预计吞吐提升但仍未达到 10% 目标。',
        '前提与风险：效果为经验估计，需现场复测。',
      ].join('\n\n'),
      answerCheck: { ok: true, violations: [], source: 'llm' },
      intent: 'user_experience',
      scope: { scenario: '校园', start: '2026-01-02 13:00:00', end: '2026-01-02 14:00:00' },
      diagnosis: null,
      chart: null,
      subject: { type: 'user', id: 'UE-03', servingAps: ['AP-01', 'AP-02'], primaryAp: 'AP-01', samples: 60 },
      userAssessment: {
        dataStatus: 'ready',
        windowAssessment: 'exceeded',
        endState: 'warning',
        policy: { version: 'v2', source: '项目暂定经验门槛，未进行实网标定。', badShareLimit: 0.1, persistentMinutes: 5 },
        checks: [],
        anomalySpans: [],
      },
      plans: [{
        id: 'PLAN-1',
        name: '下调天线下倾角',
        goal: { status: 'pending', baseline: 34.7, percent: 10, target: 38.2, predicted: null, gap: null, improvementPct: null },
      }],
    },
  }));
  assert.match(standardMarkup, /UE-03 · 目标评估/);
  assert.match(standardMarkup, /指标规则研判 · 数字已核对/);
  assert.match(standardMarkup, /整窗体验未达目标/);
  assert.match(standardMarkup, /判断依据/);
  assert.match(standardMarkup, /处理建议/);
  assert.match(standardMarkup, /处理与预估/);
  assert.match(standardMarkup, /原因与限制/);
  assert.equal((standardMarkup.match(/ain-diagnosis-section /g) || []).length, 4);
  assert.doesNotMatch(standardMarkup, /回答由大模型生成/);
  assert.doesNotMatch(standardMarkup, /切换到标准分析/);

  const historyFailureMarkup = renderToStaticMarkup(React.createElement(V2Result, { result: rejected }));
  assert.match(historyFailureMarkup, /已隐藏回答/);
  assert.doesNotMatch(historyFailureMarkup, /切换到标准分析/);
  const historyPlanMarkup = renderToStaticMarkup(React.createElement(V2Plan, {
    view: {
      pending: false,
      error: '',
      result: fieldResponse,
      question: '分析 AP-01',
      window: null,
      requestId: 10,
    },
  }));
  assert.match(historyPlanMarkup, /候选方案/);
  assert.doesNotMatch(historyPlanMarkup, /ain-v2-plan-action/);

  console.log('PASS 深度分析请求字段、非零业务码 data、240 秒超时、关键数据与原因字段解析、presentation 解析与渲染回退、数据不足与可读证据/方案字段、预测研判 V2（快照字段/预测图表/不回退/记录搜索）');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});

import type { CSSProperties } from "react";
import { Link } from "react-router-dom";
import HomeScene from "./HomeScene";
import { SCENE_META } from "./scene";
import type { SceneKey } from "./scene";
import useReveal from "./useReveal";
import "./HomePage.css";

// 用户要求：首屏场景切换条整条移除，场景固定为智慧校园（插画与场景说明保留）。
// 需要恢复四项切换时，可从 backup/homepage-2026-11-24/ 或
// `git checkout e8ea01b -- frontend/src/pages/home/` 取回，scene.js 里的四套场景一直没动。
const scene: SceneKey = "campus";

const capabilities = [
  {
    kind: "observe",
    title: "观察与研判",
    description: "查看空间分布与趋势，固定时刻提问并核查证据。",
  },
  {
    kind: "forecast",
    title: "预测与预警",
    description: "查看未来频谱风险与区域态势，理解趋势变化。",
  },
  {
    kind: "plan",
    title: "方案与评估",
    description: "比较候选方案，调整参数并重新评估预计效果。",
  },
  {
    kind: "record",
    title: "分析记录",
    description: "按问题回看研判、证据与评估，支持搜索导出。",
  },
] as const;

function FeatureIcon({ kind }: { kind: typeof capabilities[number]["kind"] }) {
  return <svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false">
    {kind === "observe" ? <>
      <path d="M12 21s7-5.4 7-11a7 7 0 1 0-14 0c0 5.6 7 11 7 11Z" />
      <circle cx="12" cy="10" r="2.4" />
    </> : kind === "forecast" ? <>
      <path d="M4 17.5 9.5 11l4 3.6L20 6" />
      <path d="M15 6h5v5" />
    </> : kind === "plan" ? <>
      <rect x="4" y="4" width="7" height="16" rx="2" />
      <rect x="13" y="9" width="7" height="11" rx="2" />
    </> : <>
      <rect x="5" y="3.5" width="14" height="17" rx="2.4" />
      <path d="M9 8.5h6M9 12h6M9 15.5h3.5" />
    </>}
  </svg>;
}

// 入场错峰延迟；用 CSS 变量把节奏交给样式层，逻辑里只声明序号。
const delay = (ms: number) => ({ "--d": `${ms}ms` } as CSSProperties);

export default function HomePage() {
  useReveal();

  return <main className="ain-home">
    <section className="hp-hero" aria-labelledby="home-title">
      <HomeScene scene={scene} fast={false} />
      <div className="hp-hero-veil" aria-hidden="true" />

      <div className="hp-wrap hp-hero-inner">
        <div className="hp-hero-copy">
          <p className="hp-hero-kicker" data-reveal style={delay(100)}>无线网络 · 智能分析</p>
          <h1 id="home-title" data-reveal style={delay(200)}>
            看见网络变化，<br />
            <span className="hp-grad">让每个判断有据可循。</span>
          </h1>
          <p className="hp-hero-sub" data-reveal style={delay(330)}>观察网络，研判原因，比较预计效果。</p>

          <div className="hp-hero-actions" data-reveal style={delay(450)}>
            <Link className="hp-btn" to="/workbench">
              进入网络工作台
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M4 12h14M13 6l6 6-6 6" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
            </Link>
          </div>
        </div>
      </div>

      <div className="hp-hero-dock" data-reveal style={delay(900)}>
        {/* 场景切换胶囊已按用户要求移除，只保留当前场景说明（插画仍是校园）。 */}
        <p key={scene} className="hp-scene-caption">{SCENE_META[scene].caption}</p>
      </div>
    </section>

    <section className="hp-caps" id="home-capabilities" tabIndex={-1} aria-label="核心能力">
      <div className="hp-wrap">
        <div className="hp-caps-grid">
          {capabilities.map((item, index) => <article className="hp-cap" key={item.kind} data-reveal style={delay(index * 90)}>
            <span className="hp-cap-icon"><FeatureIcon kind={item.kind} /></span>
            <h3>{item.title}</h3>
            <p className="hp-cap-desc">{item.description}</p>
          </article>)}
        </div>
        <p className="hp-boundary" data-reveal style={delay(360)}>
          演示边界：历史 CSV 回放；仿真配置只影响生效后的 RSRP/PRB；频谱预警仍基于原始频谱。
        </p>
      </div>
    </section>
  </main>;
}

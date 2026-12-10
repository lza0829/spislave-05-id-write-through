import { useCallback, useEffect, useState } from 'react'

const tabs = ['片册厅', '线态板', '寄存墙', '对谈席', '节拍卷', '综合闸', '试炼单', '双路径', '运行灯']

async function api(path, opts) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  })
  if (!res.ok) {
    const t = await res.text()
    throw new Error(t || res.statusText)
  }
  return res.json()
}

function Badge({ ok, text }) {
  return <span className={`badge ${ok ? 'ok' : 'bad'}`}>{text}</span>
}

export default function App() {
  const [tab, setTab] = useState('片册厅')
  const [busy, setBusy] = useState(false)
  const [flash, setFlash] = useState('')
  const [status, setStatus] = useState(null)
  const [catalog, setCatalog] = useState(null)
  const [lines, setLines] = useState(null)
  const [regs, setRegs] = useState(null)
  const [wave, setWave] = useState(null)
  const [limits, setLimits] = useState(null)
  const [drills, setDrills] = useState([])
  const [drillRows, setDrillRows] = useState([])
  const [exportText, setExportText] = useState('')
  const [exportStamp, setExportStamp] = useState('')
  const [exportHistory, setExportHistory] = useState([])
  const [paths, setPaths] = useState(null)
  const [evidence, setEvidence] = useState(null)

  const refreshStatus = useCallback(async () => {
    setStatus(await api('/api/status'))
  }, [])

  const loadTab = useCallback(
    async (name) => {
      setBusy(true)
      setFlash('')
      try {
        if (name === '运行灯' || name === '片册厅') await refreshStatus()
        if (name === '片册厅') setCatalog(await api('/api/catalog'))
        if (name === '线态板' || name === '对谈席') {
          setLines(await api('/api/lines'))
          setWave(await api('/api/wave'))
        }
        if (name === '寄存墙') setRegs(await api('/api/regs'))
        if (name === '节拍卷') setWave(await api('/api/wave'))
        if (name === '双路径') setPaths(null)
        if (name === '综合闸') {
          const r = await api('/api/limits')
          setLimits(r.门槛)
        }
        if (name === '试炼单') {
          const d = await api('/api/drills')
          setDrills(d.试炼 || [])
        }
      } catch (e) {
        setFlash(String(e.message || e))
      } finally {
        setBusy(false)
      }
    },
    [refreshStatus],
  )

  useEffect(() => {
    loadTab(tab)
  }, [tab, loadTab])

  useEffect(() => {
    refreshStatus().catch(() => {})
  }, [refreshStatus])

  async function runSim() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/sim/run', { method: 'POST' })
      setWave({ 节拍: r.仿真?.节拍 || [], 摘要: r.仿真?.日志摘要, 通过: r.仿真?.通过 })
      setLimits(r.门槛)
      setFlash(r.仿真?.日志摘要 || '仿真完成')
      await refreshStatus()
      if (tab === '线态板' || tab === '对谈席') setLines(await api('/api/lines'))
      if (tab === '寄存墙') setRegs(await api('/api/regs'))
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runSynth() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/synth/run', { method: 'POST' })
      setLimits(r.门槛)
      setFlash(r.综合?.说明 || '综合完成')
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runDrill(code) {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/drill/run', {
        method: 'POST',
        body: JSON.stringify({ 编号: code }),
      })
      const row = r.结果
      setDrillRows((prev) => {
        const rest = prev.filter((x) => x.编号 !== row.编号)
        return [...rest, row]
      })
      setFlash(`${row.标题} · ${row.核对通过 ? '通过' : '未过'} · ${row.说明}`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runAllDrills() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/drill/run-all', { method: 'POST' })
      setDrillRows(r.明细 || [])
      setLimits(r.门槛)
      setFlash(`整批试炼 · 未过 ${r.未过条数} · 耗时 ${r.耗时毫秒} ms`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function exportSummary() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/export/summary')
      setExportText(r.正文 || '')
      setExportStamp(r.导出时刻 || '')
      setExportHistory((prev) => [
        ...prev.slice(-5),
        { 时刻: r.导出时刻, 整包通过: r.整包通过, 仿真轮次: r.仿真轮次时间 },
      ])
      setFlash(r.整包通过 ? '片况摘要已导出 · 门闩齐绿' : '片况摘要已导出 · 仍有门闩未过')
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runEvidence() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/evidence/run', { method: 'POST' })
      setEvidence(r)
      setExportHistory((prev) => [
        ...prev.slice(-5),
        { 时刻: r.绿态?.导出时刻, 整包通过: r.绿态?.整包通过, 仿真轮次: '绿态' },
        { 时刻: r.红态?.导出时刻, 整包通过: false, 仿真轮次: '红态负例' },
      ])
      setExportStamp(r.绿态?.导出时刻 || '')
      setFlash(
        `红态${r.红态被拦 ? '已拦' : '漏过'} · 绿态${r.绿态可核 ? '可核' : '未齐'} · 时刻${
          r.时刻分开 ? '分开' : '相同'
        }`,
      )
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runPaths() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/paths/run', { method: 'POST' })
      setPaths(r)
      setLimits(r.证据?.门闩 || null)
      setExportText('')
      setFlash(
        `${r.路径?.map((p) => `${p.名称}${p.整包通过 ? '全绿' : '有红'}`).join(' · ')} · 同轮 ${
          r.证据?.整包通过 ? '可核' : '未齐'
        }`,
      )
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand-mark">
          <h1>片从</h1>
          <span>串行从片观测台 · 装帧与寄存器门闩</span>
        </div>
        <div className="live-chips">
          <span className={`chip ${status?.仿真器就绪 ? 'on' : 'off'}`}>
            仿真器 {status?.仿真器就绪 ? '就绪' : '未就绪'}
          </span>
          <span className={`chip ${status?.综合器就绪 ? 'on' : 'off'}`}>
            综合器 {status?.综合器就绪 ? '就绪' : '未就绪'}
          </span>
          <span className="chip">仿真 {status?.仿真次数 ?? 0}</span>
          <span className="chip">综合 {status?.综合次数 ?? 0}</span>
          <span className="chip">试炼 {status?.试炼次数 ?? 0}</span>
        </div>
      </header>

      <nav className="nav-rail">
        {tabs.map((name) => (
          <button key={name} className={tab === name ? 'active' : ''} onClick={() => setTab(name)}>
            {name}
          </button>
        ))}
      </nav>

      <main className="main">
        {flash && <div className="flash">{flash}</div>}

        {tab === '片册厅' && (
          <section className="panel">
            <h2>片册厅</h2>
            <p className="lead">四套时序档从片实例。页面只展示表格与摘要，不堆原始数据块。</p>
            <div className="toolbar">
              <button className="action secondary" disabled={busy} onClick={() => loadTab('片册厅')}>
                刷新片册
              </button>
              <button className="action" disabled={busy} onClick={runSim}>
                跑仿真
              </button>
              <button className="action" disabled={busy} onClick={exportSummary}>
                导出片况摘要
              </button>
            </div>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>编号</th>
                    <th>片名</th>
                    <th>时钟极性</th>
                    <th>采样相位</th>
                    <th>位宽</th>
                    <th>寄存器格</th>
                    <th>说明</th>
                  </tr>
                </thead>
                <tbody>
                  {(catalog?.实例 || []).map((p) => (
                    <tr key={p.编号}>
                      <td>{p.编号}</td>
                      <td>{p.片名}</td>
                      <td>{p.时钟极性}</td>
                      <td>{p.采样相位}</td>
                      <td>{p.位宽}</td>
                      <td>{p.寄存器格}</td>
                      <td>{p.说明}</td>
                    </tr>
                  ))}
                  {!catalog?.实例?.length && (
                    <tr>
                      <td colSpan={7} className="muted">
                        暂无实例。
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            {exportText && <pre className="export-box">{exportText}</pre>}
          </section>
        )}

        {tab === '线态板' && (
          <section className="panel">
            <h2>线态板</h2>
            <p className="lead">片选、时钟、串入串出与忙灯末态。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSim}>
                跑仿真
              </button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('线态板')}>
                刷新线态
              </button>
            </div>
            <div className="wire-board">
              <div className="wire">
                <div className="name">片选</div>
                <div className="val">{lines?.片选 ?? '-'}</div>
              </div>
              <div className="wire">
                <div className="name">时钟</div>
                <div className="val">{lines?.时钟 ?? '-'}</div>
              </div>
              <div className="wire">
                <div className="name">串入</div>
                <div className="val">{lines?.串入 ?? '-'}</div>
              </div>
              <div className="wire">
                <div className="name">串出</div>
                <div className="val">{lines?.串出 ?? '-'}</div>
              </div>
              <div className="wire">
                <div className="name">忙灯</div>
                <div className="val">{lines?.忙 ?? '-'}</div>
              </div>
            </div>
            <p className="lead" style={{ marginTop: '1rem' }}>
              仿真 {lines?.仿真通过 ? <Badge ok text="通过" /> : <Badge ok={false} text="未过或未跑" />}
            </p>
          </section>
        )}

        {tab === '寄存墙' && (
          <section className="panel">
            <h2>寄存墙</h2>
            <p className="lead">八格寄存器末值。身份与版本只读；身份须与接口两侧同轮相等，禁写须在标志可核。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSim}>
                跑仿真
              </button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('寄存墙')}>
                刷新寄存
              </button>
            </div>
            <div className="kv">
              {[
                ['身份', regs?.身份],
                ['状态', regs?.状态],
                ['控制', regs?.控制],
                ['数据', regs?.数据],
                ['计数', regs?.计数],
                ['标志', regs?.标志],
                ['影子', regs?.影子],
                ['版本', regs?.版本],
              ].map(([k, v]) => (
                <div className="card" key={k}>
                  <div className="k">{k}</div>
                  <div className="v">{v ?? '-'}</div>
                </div>
              ))}
            </div>
            <div className="kv" style={{ marginTop: '0.6rem' }}>
              <div className="card">
                <div className="k">身份（接口侧读回）</div>
                <div className="v">{regs?.接口身份 ?? '-'}</div>
              </div>
              <div className="card">
                <div className="k">身份两侧同轮</div>
                <div className="v">
                  {regs?.身份 != null && regs?.接口身份 != null ? (
                    <Badge ok={regs.身份 === regs.接口身份} text={regs.身份 === regs.接口身份 ? '相等' : '不等'} />
                  ) : (
                    '-'
                  )}
                </div>
              </div>
              <div className="card">
                <div className="k">复位前标志</div>
                <div className="v">{regs?.复位前标志 ?? '-'}</div>
              </div>
              <div className="card">
                <div className="k">轮次时间</div>
                <div className="v" style={{ fontSize: '0.82rem' }}>{regs?.轮次时间 ?? '-'}</div>
              </div>
            </div>
            {(regs?.写穿?.length || regs?.标志缺失?.length || regs?.版本写穿?.length) ? (
              <div className="flash bad-note">
                红态：{regs?.写穿?.length ? `身份被写穿 ${regs.写穿.length} 笔 · ` : ''}
                {regs?.版本写穿?.length ? `版本被写穿 ${regs.版本写穿.length} 笔 · ` : ''}
                {regs?.标志缺失?.length ? `标志缺失 ${regs.标志缺失.length} 笔` : ''}
              </div>
            ) : (
              <div className="flash ok-note">
                绿态：身份页面/接口 {regs?.身份}/{regs?.接口身份} 不变，写企图留痕见下。
              </div>
            )}
            <div className="scroll" style={{ marginTop: '0.8rem', maxHeight: 220 }}>
              <table>
                <thead>
                  <tr>
                    <th>类别</th>
                    <th>时序档</th>
                    <th>写入值</th>
                    <th>标志</th>
                  </tr>
                </thead>
                <tbody>
                  {(regs?.写企图 || []).map((a, i) => (
                    <tr key={i}>
                      <td>{a.类别 === 'id' ? '身份' : a.类别 === 'ver' ? '版本' : a.类别}</td>
                      <td>{a.时序档}</td>
                      <td>{a.写入值}</td>
                      <td>
                        {(parseInt(a.标志 || '0', 16) & 0x02) !== 0 ? (
                          <Badge ok text={`${a.标志} 含禁写`} />
                        ) : (
                          <Badge ok={false} text={`${a.标志} 缺禁写`} />
                        )}
                      </td>
                    </tr>
                  ))}
                  {!(regs?.写企图 || []).length && (
                    <tr>
                      <td colSpan={4} className="muted">尚无写企图记录，先跑仿真。</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            <div className="scroll" style={{ marginTop: '1rem' }}>
              <table>
                <thead>
                  <tr>
                    <th>址</th>
                    <th>名</th>
                    <th>可写</th>
                    <th>说明</th>
                  </tr>
                </thead>
                <tbody>
                  {(regs?.册 || catalog?.寄存器 || []).map((r) => (
                    <tr key={r.址}>
                      <td>{r.址}</td>
                      <td>{r.名}</td>
                      <td>{r.可写}</td>
                      <td>{r.说明}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {tab === '对谈席' && (
          <section className="panel">
            <h2>对谈席</h2>
            <p className="lead">主端激励后的读写结果摘要。只看表格，不贴原始数据块。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSim}>
                跑仿真
              </button>
            </div>
            <div className="kv">
              <div className="card">
                <div className="k">节拍行数</div>
                <div className="v">{(wave?.节拍 || []).length}</div>
              </div>
              <div className="card">
                <div className="k">仿真</div>
                <div className="v">{wave?.通过 ? '通过' : '未过'}</div>
              </div>
              <div className="card">
                <div className="k">摘要</div>
                <div className="v" style={{ fontSize: '0.95rem' }}>
                  {wave?.摘要 || '-'}
                </div>
              </div>
            </div>
          </section>
        )}

        {tab === '节拍卷' && (
          <section className="panel">
            <h2>节拍卷</h2>
            <p className="lead">仿真节拍表。可纵览片选与寄存器随拍变化，末尾附写企图段。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSim}>
                跑仿真
              </button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('节拍卷')}>
                刷新节拍
              </button>
            </div>
            <div className="scroll" style={{ maxHeight: 260 }}>
              <table>
                <thead>
                  <tr>
                    <th>时序档</th>
                    <th>类别</th>
                    <th>写入值</th>
                    <th>标志</th>
                  </tr>
                </thead>
                <tbody>
                  {(wave?.写企图 || []).map((a, i) => (
                    <tr key={i}>
                      <td>{a.时序档}</td>
                      <td>{a.类别 === 'id' ? '身份写企图' : a.类别 === 'ver' ? '版本写企图' : a.类别}</td>
                      <td>{a.写入值}</td>
                      <td>
                        {(parseInt(a.标志 || '0', 16) & 0x02) !== 0 ? (
                          <Badge ok text={a.标志} />
                        ) : (
                          <Badge ok={false} text={a.标志} />
                        )}
                      </td>
                    </tr>
                  ))}
                  {!(wave?.写企图 || []).length && (
                    <tr>
                      <td colSpan={4} className="muted">尚无写企图段。</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            <div className="scroll" style={{ marginTop: '0.8rem' }}>
              <table>
                <thead>
                  <tr>
                    <th>节拍</th>
                    <th>时序档</th>
                    <th>片选</th>
                    <th>时钟</th>
                    <th>串入</th>
                    <th>串出</th>
                    <th>忙</th>
                    <th>身份</th>
                    <th>数据</th>
                    <th>标志</th>
                    <th>计数</th>
                  </tr>
                </thead>
                <tbody>
                  {(wave?.节拍 || []).slice(-80).map((r) => (
                    <tr key={r.节拍}>
                      <td>{r.节拍}</td>
                      <td>{r.时序档}</td>
                      <td>{r.片选}</td>
                      <td>{r.时钟}</td>
                      <td>{r.串入}</td>
                      <td>{r.串出}</td>
                      <td>{r.忙}</td>
                      <td>{r.身份}</td>
                      <td>{r.数据}</td>
                      <td>{r.标志}</td>
                      <td>{r.计数}</td>
                    </tr>
                  ))}
                  {!wave?.节拍?.length && (
                    <tr>
                      <td colSpan={11} className="muted">
                        尚无节拍，先跑仿真。
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {tab === '综合闸' && (
          <section className="panel">
            <h2>综合闸</h2>
            <p className="lead">综合锁存检查与耗时门闩。五门须同轮可齐。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runSynth}>
                跑综合
              </button>
              <button className="action" disabled={busy} onClick={runSim}>
                跑仿真
              </button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('综合闸')}>
                刷新门闩
              </button>
            </div>
            <div className="kv">
              {Object.entries(limits || {}).map(([name, g]) => (
                <div className="card" key={name}>
                  <div className="k">
                    {name} {g.通过 ? <Badge ok text="过" /> : <Badge ok={false} text="未过" />}
                  </div>
                  <div className="v" style={{ fontSize: '0.92rem', fontWeight: 500 }}>
                    {g.说明}
                    {g.实际毫秒 != null ? ` · ${g.实际毫秒} ms` : ''}
                    {g.实际 != null && g.实际毫秒 == null ? ` · 实际 ${g.实际}` : ''}
                  </div>
                </div>
              ))}
              {!limits && <p className="muted">尚未拉取门闩。</p>}
            </div>
          </section>
        )}

        {tab === '试炼单' && (
          <section className="panel">
            <h2>试炼单</h2>
            <p className="lead">内置装帧、读写、释放与标志类试炼。</p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runAllDrills}>
                跑全部试炼
              </button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('试炼单')}>
                刷新列表
              </button>
            </div>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>编号</th>
                    <th>标题</th>
                    <th>说明</th>
                    <th>期望</th>
                    <th>结果</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {drills.map((d) => {
                    const hit = drillRows.find((x) => x.编号 === d.编号)
                    return (
                      <tr key={d.编号}>
                        <td>{d.编号}</td>
                        <td>{d.标题}</td>
                        <td>{d.说明}</td>
                        <td>{d.期望}</td>
                        <td>
                          {hit ? (
                            <Badge ok={hit.核对通过} text={hit.核对通过 ? '通过' : '未过'} />
                          ) : (
                            <span className="muted">未跑</span>
                          )}
                        </td>
                        <td>
                          <button className="action secondary" disabled={busy} onClick={() => runDrill(d.编号)}>
                            跑试炼
                          </button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {tab === '双路径' && (
          <section className="panel">
            <h2>双路径</h2>
            <p className="lead">
              路径甲：仿真 → 寄存墙 → 试炼单 → 导出 → 综合。路径乙：导出 → 仿真 → 综合 → 试炼单 → 寄存墙（相对甲为倒序）。两边只读结论同轮可核。
            </p>
            <div className="toolbar">
              <button className="action" disabled={busy} onClick={runPaths}>
                跑两条路径
              </button>
              <button className="action" disabled={busy} onClick={runEvidence}>
                留红绿两态
              </button>
              <button className="action secondary" disabled={busy} onClick={() => loadTab('双路径')}>
                清空
              </button>
            </div>
            {(paths?.路径 || []).map((p) => (
              <div key={p.名称} className="path-block">
                <div className="path-head">
                  <span className="path-name">{p.名称}</span>
                  <Badge ok={p.整包通过} text={p.整包通过 ? '全绿' : '有红'} />
                  <span className="muted path-seq">{p.次序.join(' → ')}</span>
                </div>
                <div className="kv">
                  {p.步骤.map((s) => (
                    <div className="card" key={s.步骤}>
                      <div className="k">
                        {s.步骤} {s.通过 ? <Badge ok text="过" /> : <Badge ok={false} text="未过" />}
                      </div>
                      <div className="v" style={{ fontSize: '0.82rem', fontWeight: 500 }}>{s.结论}</div>
                    </div>
                  ))}
                </div>
              </div>
            ))}
            {paths?.证据 && (
              <div className="kv" style={{ marginTop: '0.6rem' }}>
                <div className="card">
                  <div className="k">同轮身份（页/接口）</div>
                  <div className="v" style={{ fontSize: '0.9rem' }}>
                    {paths.证据.身份页}/{paths.证据.身份接口}
                  </div>
                </div>
                <div className="card">
                  <div className="k">禁写试炼</div>
                  <div className="v" style={{ fontSize: '0.85rem' }}>
                    {paths.证据.禁写试炼?.通过 ? <Badge ok text="通过" /> : <Badge ok={false} text="未过" />}
                  </div>
                </div>
                <div className="card">
                  <div className="k">整包同轮</div>
                  <div className="v" style={{ fontSize: '0.85rem' }}>
                    {paths.证据.整包通过 ? <Badge ok text="齐绿" /> : <Badge ok={false} text="有红" />}
                  </div>
                </div>
                <div className="card">
                  <div className="k">次数皆增</div>
                  <div className="v" style={{ fontSize: '0.85rem' }}>
                    {paths.运行灯?.次数皆增 ? <Badge ok text="是" /> : <Badge ok={false} text="否" />}
                  </div>
                </div>
              </div>
            )}
            {!paths && <p className="muted">尚未跑路径。</p>}

            {evidence && (
              <div className="grid-2" style={{ marginTop: '1rem' }}>
                <div className="panel" style={{ boxShadow: 'none' }}>
                  <h2 style={{ fontSize: '1.05rem' }}>红态 · 身份被写穿 / 标志缺失</h2>
                  <div className="kv">
                    <div className="card">
                      <div className="k">身份页/接口</div>
                      <div className="v" style={{ fontSize: '0.9rem' }}>
                        {evidence.红态?.证据?.身份页}/{evidence.红态?.证据?.身份接口}
                      </div>
                    </div>
                    <div className="card">
                      <div className="k">标志 / 复位前</div>
                      <div className="v" style={{ fontSize: '0.9rem' }}>
                        {evidence.红态?.证据?.标志}/{evidence.红态?.证据?.复位前标志}
                      </div>
                    </div>
                    <div className="card">
                      <div className="k">禁写试炼</div>
                      <div className="v" style={{ fontSize: '0.85rem' }}>
                        {evidence.红态?.证据?.禁写试炼?.通过 ? <Badge ok text="过" /> : <Badge ok={false} text="未过" />}
                      </div>
                    </div>
                    <div className="card">
                      <div className="k">导出时刻</div>
                      <div className="v" style={{ fontSize: '0.8rem' }}>{evidence.红态?.导出时刻}</div>
                    </div>
                  </div>
                </div>
                <div className="panel" style={{ boxShadow: 'none' }}>
                  <h2 style={{ fontSize: '1.05rem' }}>绿态 · 身份不变且标志可核</h2>
                  <div className="kv">
                    <div className="card">
                      <div className="k">身份页/接口</div>
                      <div className="v" style={{ fontSize: '0.9rem' }}>
                        {evidence.绿态?.证据?.身份页}/{evidence.绿态?.证据?.身份接口}
                      </div>
                    </div>
                    <div className="card">
                      <div className="k">复位前标志</div>
                      <div className="v" style={{ fontSize: '0.9rem' }}>{evidence.绿态?.证据?.复位前标志}</div>
                    </div>
                    <div className="card">
                      <div className="k">禁写试炼</div>
                      <div className="v" style={{ fontSize: '0.85rem' }}>
                        {evidence.绿态?.证据?.禁写试炼?.通过 ? <Badge ok text="过" /> : <Badge ok={false} text="未过" />}
                      </div>
                    </div>
                    <div className="card">
                      <div className="k">导出时刻</div>
                      <div className="v" style={{ fontSize: '0.8rem' }}>{evidence.绿态?.导出时刻}</div>
                    </div>
                  </div>
                </div>
              </div>
            )}
            {evidence && (
              <p className="lead" style={{ marginTop: '0.7rem' }}>
                两份导出时刻{evidence.时刻分开 ? '已分开' : '未分开'} · 红态{evidence.红态被拦 ? '被闸拦下' : '漏过'} · 绿态
                {evidence.绿态可核 ? '同轮可核' : '未齐'}。
              </p>
            )}
          </section>
        )}

        {tab === '运行灯' && (
          <section className="panel">
            <h2>运行灯</h2>
            <p className="lead">{status?.说明 || '服务计数与工具就绪。'}</p>
            <div className="toolbar">
              <button className="action secondary" disabled={busy} onClick={() => loadTab('运行灯')}>
                刷新运行灯
              </button>
              <button className="action" disabled={busy} onClick={exportSummary}>
                导出片况摘要
              </button>
            </div>
            <div className="kv">
              <div className="card">
                <div className="k">仿真次数</div>
                <div className="v">{status?.仿真次数 ?? 0}</div>
              </div>
              <div className="card">
                <div className="k">综合次数</div>
                <div className="v">{status?.综合次数 ?? 0}</div>
              </div>
              <div className="card">
                <div className="k">试炼次数</div>
                <div className="v">{status?.试炼次数 ?? 0}</div>
              </div>
              <div className="card">
                <div className="k">进程异常</div>
                <div className="v">{status?.进程异常 ?? 0}</div>
              </div>
              <div className="card">
                <div className="k">实例数</div>
                <div className="v">{status?.实例数 ?? 0}</div>
              </div>
              <div className="card">
                <div className="k">次数皆增（较开轮）</div>
                <div className="v" style={{ fontSize: '0.9rem' }}>
                  {status?.次数皆增 ? <Badge ok text="是" /> : <Badge ok={false} text="否" />}
                </div>
              </div>
            </div>
            {exportStamp && (
              <p className="lead" style={{ marginTop: '0.8rem' }}>
                最近导出时刻：<strong>{exportStamp}</strong>
              </p>
            )}
            {exportHistory.length > 0 && (
              <div className="scroll" style={{ maxHeight: 160 }}>
                <table>
                  <thead>
                    <tr>
                      <th>导出时刻</th>
                      <th>仿真轮次</th>
                      <th>整包</th>
                    </tr>
                  </thead>
                  <tbody>
                    {exportHistory.map((e, i) => (
                      <tr key={i}>
                        <td>{e.时刻}</td>
                        <td>{e.仿真轮次 || '-'}</td>
                        <td>{e.整包通过 ? <Badge ok text="齐绿" /> : <Badge ok={false} text="有红" />}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {exportText && <pre className="export-box">{exportText}</pre>}
          </section>
        )}
      </main>
    </div>
  )
}

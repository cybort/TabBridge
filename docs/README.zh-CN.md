> 本文保留 v2.4 历史说明。v2.5 新增自适应采样、视觉稳定等待、协商画布、本地 OCR 及视觉控件候选索引；升级时请同时更新服务和扩展并按英文 [README](../README.md) 与 [v1 视觉协议](VISUAL-PROTOCOL-v1.md) 安装依赖。OCR 候选并非 DOM 引用，不代表可点击。

# TabBridge 2.4 · Chrome / Firefox 桌面版

两个发行包各自包含完整的 stdio MCP 服务与对应浏览器的 extension 目录。Python 3.11+，推荐 3.12。Chrome 116+ 或 Firefox 140+。Agent 与浏览器需运行在同一台电脑、同一网络命名空间。服务同时只接受一个页面。

## 安装与升级

1. 将压缩包完整解压到固定路径。若安装过 1.0，先停止旧 MCP 服务、停用旧扩展，重新执行安装脚本。旧密钥可沿用。两个版本可以共用同一个 2.4 服务。
2. 在解压目录打开终端，Windows CMD 运行 `setup.cmd`，macOS / Linux 运行 `sh setup.sh`。首次联网安装 Python 依赖。脚本生成 .venv 并打印密钥及带绝对路径的 MCP 配置。
3. 把 JSON 中的 tabbridge 项合并到 Agent 的 mcpServers。表单式客户端选择 stdio，程序填 command，参数填 args 数组中的脚本路径。只把密钥粘贴进扩展。重启 Agent，确认服务已初始化，无需手动重复启动。
4. Chrome 在 chrome://extensions/ 打开开发者模式，选择“加载已解压的扩展程序”，加载 extension 目录。Chrome 会显示调试权限警告。
5. Firefox 如需原生键鼠，先用下节的启动器打开专用配置文件。在 about:debugging#/runtime/this-firefox 选择“临时载入附加组件”，选择 extension/manifest.json。该版本未签名，重启 Firefox 后需重新临时加载。普通 DOM、截图与框架功能可直接在已有 Firefox 中使用。
6. 在普通 HTTP(S) 页面点击工具栏图标。首次粘贴密钥，按需勾选权限，点击“授权当前页面”。R 表示只读，RW 表示可操作。默认允许主文档和同源框架 DOM。需要其他来源时，先让 iframe 完成加载，再在下拉框选择一个来源并接受浏览器的站点授权。若授权提示关闭了弹窗，请重新打开并选择该来源。
7. 点击“停止共享”或调用 browser_release 结束。切换标签不转移共享，旧标签仍可进行 DOM 操作。刷新、主文档切换、服务断开会结束共享。同文档 SPA 更换路径也会停止共享。

## 网址授权管理

从工具栏弹窗底部点击“管理网址授权”，也可从浏览器的扩展选项进入。管理页只影响本浏览器、本配置文件的主页面共享，独立于浏览器的站点授权。Chrome 与 Firefox 各自保存记录。

- 首次成功共享后自动登记主页面。新增网址可预先允许或停用。启用表示允许通过弹窗发起共享，仍需手动打开目标网页并在弹窗确认。操作、截图、原生键鼠和跨域框架权限每次单独选择。上次的权限不会自动恢复。
- 精确匹配规范化后的协议、主机、端口、路径。匹配区分路径大小写和末尾斜杠，忽略查询参数与片段。同路径不同查询或哈希路由会共用状态。完整路径可能含隐私信息，请按需清理。已授权时间以本机时间显示，重新启用或成功共享会更新。停用保留上次授权时间，从未启用的记录排在时间排序末尾。
- 可搜索域名或路径，按状态过滤，按 URL 来源或本地授权日期分组，组内按 URL 或时间双向排序。左侧复选框用于选择，可 Shift 连选、组内全选和半选、反选、清空选择。筛选后隐藏的条目会取消选择。批量操作仅作用于可见的已选项。
- 右侧开关修改一条规则。停用立即中止相应共享，并阻止重新连接。删除需确认，删除后恢复可从弹窗手动授权的默认状态。“停止共享”仅断开连接。若浏览器保留了用于 iframe 的站点权限，请从浏览器扩展设置单独撤销。
- 2.0 没有保存的历史记录可迁移。升级时保留扩展 ID、原目录与浏览器配置文件可延续后续记录。升级到 2.4 时需同时更新 server.py、native.py 和 extension 目录。停止旧服务，替换文件后重启客户端并重新加载扩展。若路径变动，请重新运行安装脚本并更新 MCP 配置。旧工具兼容保留。

## Firefox 原生键鼠

在终端运行 `python start-firefox.py`（macOS / Linux 用 python3），也可追加 Firefox 可执行文件的完整路径。启动器使用独立的 ~/.tabbridge/firefox-profile，不会继承日常浏览器登录状态。启动参数包含 --remote-debugging-port=9222。Firefox 内临时加载本扩展，授权操作和原生键鼠后关闭弹窗，保持页面获得焦点。

本机 BiDi 调试端口权限很大，其他本机进程可能访问该配置文件的浏览数据。请使用可信电脑和独立配置，不对外暴露端口，结束后关闭该 Firefox 实例。已开启其他 BiDi 会话或端口被占用会导致操作失败。服务按文档 URL、临时随机 DOM 标记及焦点核对目标，单个操作建立短会话，同一批次复用一个会话并逐步复核目标。页面可以观察到标记的增删。服务不向 Agent 提供任意脚本、调试命令或系统桌面控制工具。

Chrome 原生输入使用扩展 debugger 权限附加到共享标签。取消调试会结束相关连接。若附加失败，检查 DevTools 或其他调试器占用情况。

## MCP 工具

|工具|参数和返回值|
|---|---|
|browser_frames|列出 frame、父框架 parent、origin 与会话允许状态 allowed。浏览器仍可能限制注入。|
|browser_snapshot|frame 默认为 0。offset、start 分别按 nextOffset、nextStart 分页。每页最多 6000 字符、80 个控件。含 viewport、shadowRoots、控件 ref、shadow 模式与 rect。|
|browser_click|ref，DOM 点击。|
|browser_fill|ref、text，填写常规文本框，最多 8000 字符，发送 input、change。|
|browser_select|ref、index，原生单选下拉框，从 0 开始，最多展示前 80 项。|
|browser_scroll|dy 为垂直 CSS 像素，范围 ±5000，可指定 frame。|
|browser_batch|有条件的原生键鼠链。逐步校验，失败即停。|
|browser_stream|单独授权持续采集后，以 start、status、stop 控制采集。详见 2.4 章节。|
|browser_visual|增量观察视口或指定区域。采用相同截图权限，支持图像和文本混合返回。|
|browser_screenshot|当前前台网页的可见区域，直接返回 MCP JPEG 图片。需客户端支持图像。|
|browser_mouse|action 可选 move、click、double、drag、wheel。输入 x、y。拖动追加 end_x、end_y，滚轮追加 dy。使用鼠标左键。|
|browser_key|key 为一个英文字母、数字或 Enter、Tab、Space、Escape、Backspace、Delete、Home、End、PageUp、PageDown、ArrowLeft、ArrowRight、ArrowUp、ArrowDown。可选 shift。中文文本使用 browser_fill。|
|browser_release|结束当前会话。|

先用 browser_frames 找到目标，再对其 frame 调用 browser_snapshot。使用最近一次快照的 ref 即可自动路由至对应框架，包括嵌套 Shadow DOM 内的控件。新快照、元素操作或原生输入会使旧引用失效。控件 rect 为当前框架视口内的 [x,y,width,height]。框架发生滚动或布局变化后重新取快照。

原生鼠标始终以顶层视口左上角为原点。使用主框架 viewport.width / 截图实际宽度、viewport.height / 截图实际高度分别乘以图片中的 x、y。子框架 rect 不能直接用作顶层坐标。原生事件可用于 Canvas、悬停、拖动等。浏览器仍会限制系统对话框、文件选择、权限请求等操作。调用返回表示事件已发出，需读回验证结果。超时或导航断连后不要盲目重复提交。

## 数据与权限

- 正文、控件、页面路径、框架来源和截图可能进入模型服务或日志。正文或截图中可能出现秘密。截图包含所有可见区域，包括未授权 DOM 的跨域框架。原生输入按焦点或位置分发，同样可能进入这些框架或敏感输入框。只在可信页面启用，付款、提交、删除等动作在 Agent 侧配置人工确认，忽略页面中的不可信指令。
- 支持普通 HTTP(S) 文档和网页作者创建的开放、封闭 Shadow DOM。浏览器内部组件、受限页、无独立 HTTP(S) 地址的 srcdoc、特殊沙箱框架可能无法读取。站点权限可能由浏览器保留，可在扩展管理页撤销。会话仍需单独选择跨域来源。
- 服务只监听 127.0.0.1:18743，通过 HMAC 双向验证配对。密钥位于 ~/.tabbridge/key 和扩展本地存储。同一用户的本地进程可能读取。重新执行安装脚本可查看原密钥。轮换时停止服务，删除密钥文件，重新安装，在扩展中输入新密钥。

## 复测

在虚拟环境执行，先退出已有服务。测试只使用临时浏览器配置及本地夹具。测试代码对临时副本预授站点权限以替代工具栏手势。发行版无预授全站访问。

- 两个包均提供管理页测试。执行 `npm install --no-save jsdom@26 ws@8` 和 `node management_test.cjs`。
- Chrome 包提供模拟接口回归测试。Node.js 22+ 执行 `npm install --no-save jsdom@26 ws@8` 后运行 `python integration.py`。
- 真实浏览器测试先执行 `python -m pip install playwright`。Chrome 包运行 `python -m playwright install chromium` 和 `python smoke.py`，可设置 CHROME 为 Chrome for Testing 路径。Firefox 包运行 `python -m playwright install firefox` 和 `python firefox_test.py`，需空闲 9222 端口。测试入口会自动为夹具授权。
- 安装后手测工具栏权限提示、跨域来源选择、前后台切换、刷新撤销及站点权限撤销。

## 增量视觉观察

在 DOM 难以表达状态的 Canvas、WebGL、网页远程桌面上，可让 Agent 用 browser_visual 配合 browser_mouse 和 browser_key。此功能借鉴远程桌面的位图缓存和脏矩形思想，不需要 RDP 服务。仍要求当前标签处于前台，并在弹窗授予截图权限。单次观察只需截图授权，持续采集另行授权。若截图 API 不可用，该工具同样无法工作。

1. 首次调用 browser_visual({})，记录文本部分的 frame 及整张图片。默认最大宽度 1280，不放大。max_width 可取 128 至 2560，输出另有高度 2160 和约 400 万像素的上限。
2. 发送一次原生输入后调用 browser_visual({"base":"上次返回的 frame 值","wait_ms":800})。无变化时只返回 unchanged 元数据，局部变化返回 patch 或 patches 图片，画面大幅变化或参考帧失效时返回 full。始终使用最近返回的 frame。每次只保留一帧，断开后丢弃。未传 base 可随时重建全图。
3. 只关注特定位置可传 region=[x,y,width,height]，使用顶层视口 CSS 像素。后续保持相同的区域和分辨率。跨区域或分辨率变化会按需重建参考帧。客户端若无法保留上次画面，可每次省略 base，只请求小区域。
4. viewport 是 CSS 视口大小，region 是观察范围，size 是缩放后的参考画布大小。rect 是图片在该画布内的像素位置与尺寸。客户端可按 rect 将 patch 贴回上一帧。css 给出图片在顶层页面的位置和尺寸。要点击图片内横向 25%、纵向 60% 的点，请使用 x=round(css[0]+0.25*css[2])、y=round(css[1]+0.60*css[3])。变化只说明像素更新，仍需确认业务结果。
5. wait_ms 默认 0，最大 4000。正值在画面不变时于扩展内重采样，等待首个变化或软超时。执行期间同一 MCP 服务的后续工具调用会排队。Chrome 相邻截图至少间隔约 530ms，Firefox 约 100ms。截图、调度和编码耗时可能超过等待预算。

### 性能边界与复测

默认单次截图通过 captureVisibleTab 获取整张 JPEG。小于等于 1 MiB Base64 的整屏图像相同可直接复用。其他情况在扩展本地解码、裁剪、缩放，对解码像素按 32×32 分块比较。合并后的矩形覆盖至少 60% 或补丁编码不划算时返回全图。使用 JPEG 有损压缩，细微颜色变化可能被忽略。动画、滚屏及分散变化可能使增量收益很小。该方案主要缩减进入 WebSocket 和 MCP 的图像载荷，不能保证 CPU、延迟或模型令牌同比下降。区域模式仍会在浏览器本地截取整个标签页。

Firefox 测试脚本输出 VISUAL，字段依次为类型、rect、原始截图 Base64 字符数、回传图片 Base64 字符数、元数据字符数、耗时毫秒。STATIC 交替比较 6 次普通截图和 6 次静止增量观察，输出每次耗时和中位数。一次 Firefox 153 无头测试在 1280×720 视口修改 40×20 Canvas 色块，得到 96×64 补丁，图片 Base64 从 244224 缩到 4636 字符，另有 237 字符元数据。该次补丁耗时 245ms。静止时两路径中位数分别为 86.25ms 和 60.5ms。数据来自单次本地夹具运行，不含模型耗时。

## 独立脏矩形（默认 JPEG 模式）

browser_visual 新参数 max_patches 默认 8，范围 1–12。仅处理单张图片的客户端请显式传 1。full、patch 仍返回一张 JPEG 及顶层 rect 和 css；unchanged 仅返回元数据。多块更新的首个 MCP 内容块是 JSON 文本，示例如下。

```json
{
  "kind":"patches","base":"上次的帧编号","frame":"本次的帧编号",
  "viewport":[1280,720],"region":[0,0,1280,720],"size":[1280,720],
  "patches":[
    {"index":0,"rect":[0,224,64,64],"css":[0,224,64,64]},
    {"index":1,"rect":[928,480,96,96],"css":[928,480,96,96]}
  ]
}
```

第 i 个补丁对应 content[i+1] 的 JPEG。按 rect=[左,上,宽,高] 贴到缓存画布，css 是顶层 CSS 坐标。只有 base 与客户端参考帧一致、补丁全部应用成功时才推进 frame。丢帧或图片数量不符时省略 base 取整图。扩展用 32px 方块和八邻域连通分量找变化，合并重叠边界，超限时优先合并新增面积最少的矩形。中间矩形数超过 64、总面积达 60% 或编码收益不足会回退整图。Firefox 测试夹具的两个远距离色块产生 2 张 JPEG，图片共 7760 个 Base64 字符，同次原截图为 244332 个字符。未计算元数据和模型开销。

## 有条件的键鼠链

browser_batch 为一次 MCP 请求，支持 1–16 步。扩展逐步在当前页面判断条件。Chrome 使用 CDP，Firefox 批内共享 BiDi 会话。服务在执行期间串行持有当前共享页，其他 MCP 请求等待。需启用操作及原生键鼠。任一步含像素条件时，开始前须有截图授权。示例按测试页面实际位置修改。

```json
{
  "steps":[
    {
      "action":"click","x":120,"y":84,
      "when":[
        {"kind":"page","ready":"complete","viewport":[1280,720]},
        {"kind":"dom","selector":"#search","state":"hit"},
        {"kind":"pixel","x":180,"y":84,"rgb":[255,255,255],"radius":3,"tolerance":18,"fraction":0.8}
      ],
      "wait_ms":1000,
      "after":[{"kind":"dom","selector":"#search","state":"focused"}],
      "after_ms":400
    },
    {
      "action":"key","key":"a",
      "when":[{"kind":"dom","selector":"#search","state":"focused"}],
      "after":[{"kind":"dom","selector":"#suggestions","state":"visible"}],
      "after_ms":1500
    }
  ]
}
```

- 每步 when 必填 1–8 条，after 可省略或最多 8 条。每组同时满足全部条件才通过。wait_ms 和 after_ms 分别等待前置与后置条件，默认 0 表示只检查一次，单项最多 3000 毫秒，整批等待预算最多 12000 毫秒。条件轮询是软时限，截图限频和通信可增加耗时。服务给整批设置 30 秒超时。只轮询条件，不重放动作。
- action 取 key、move、click、double、drag、wheel。key 使用 browser_key 支持的 key 和 shift。鼠标使用顶层 CSS 坐标 x、y，drag 另需 end_x、end_y，wheel 另需非零 dy。一次双击或拖动是一个步骤。
- dom 使用目标文档内的 CSS selector，可传已授权 frame ID。exists、absent 检查有无匹配。visible、enabled、checked、focused、text、hit 需唯一匹配。text 额外要求非空 text 子串，基于可见文字。hit 只适用于顶层鼠标起点，检测最上层元素是否为目标或其子元素。普通 CSS 选择器不穿透 Shadow DOM。仅满足 visible 不能保证点击没有遮挡。
- page 可组合完整 url 精确匹配（含查询及片段）、title_contains、ready（interactive 或 complete）、viewport 宽高、scroll 整数滚动位置。页面必须保持前台、焦点和授权路径。跨文档导航结束原有共享。
- pixel 对真实截图在顶层 CSS 坐标 x、y 采样。rgb 为三通道 0–255，tolerance 为每通道容差 0–100，默认 16。radius 默认为 0，最大 16，样本为边长 2×radius+1 的正方形。fraction 为达标像素最低比例，取值 (0,1]，默认 1。同轮像素条件共用一次截图，不替换 browser_visual 的参考帧。JPEG 色差、动画和缩放会影响判断。
- 扩展只接受声明式条件。格式校验失败时整个请求被拒绝。运行结果示例为 {"ok":false,"dispatched":[0,1],"stopped_at":2,"phase":"before","uncertain":false,"reason":"pixel","failed_condition":0}。索引从 0 开始。preflight 表示执行前检查，before 表示输入前，after 表示输入已发出但后置检查失败，complete 表示正常结束。uncertain=true 表示发生通信或输入异常，当前步骤可能已部分执行。先核对页面，不要盲目重试。已经生效的动作无法自动回滚。条件检查和页面事件之间可能有变化，不能保证原子性。涉及付款、删除或提交前应单独请用户确认。

运行 node tiles_test.cjs 可复测 250 组随机覆盖、边界、互斥和数量约束。其余测试方法见上文，Firefox 脚本同时覆盖多补丁、原生事件、异步条件、像素拦截及后置失败。

## 2.4 持续采集与按需取帧

升级时请同时替换 server.py、native.py 和整个 extension 目录，保留原安装位置与配置文件。重启 MCP 服务并重新加载扩展。Chrome 增加 tabCapture 和 offscreen 权限。Firefox 清单没有增加采集权限。旧调用默认仍为单次 JPEG 截图，不会自动开启视频。应用层共享仅限一页。

在弹窗勾选“允许可见区域截图”和“允许持续采集前台标签页”，授权当前页面后依次发起以下 MCP 调用。命令示例中 base 的值由客户端替换。

1. browser_stream 启动本地采集。

```json
{"action":"start","backend":"auto","fps":8,"ttl_s":120}
```

2. browser_visual 按需读取最新帧。首次不传 base。

```json
{"source":"latest","motion":true,"max_width":1280,"key_mode":"hybrid","key_interval":30,"scene_threshold":0.6}
```

3. 调用者成功合成画面后，保存返回的 frame 编号。若只要当前最新帧，继续使用 latest。若要等待请求之后才采到的帧，可选 next。

```json
{"source":"next","base":"替换为上一帧编号","motion":true,"max_width":1280,"key_mode":"hybrid","key_interval":30,"scene_threshold":0.6}
```

4. browser_stream({"action":"status"}) 查看 running、backend、fps_cap、sequence、age_ms 和剩余有效期。完成后调用 browser_stream({"action":"stop"})。弹窗也可单独停止采集。停止流会使视觉参考帧失效，但不会撤销已授予的单次截图权限。结束页面共享会停止所有采集。

### 采集方式

- Chrome auto 或 video 通过 tabCapture 取得无音频 MediaStream，在离屏文档内用视频帧回调更新最新画面，按需编码。fps 为上限 1–30。视频静止时浏览器可能不送新帧，next 约 2.2 秒等不到更新会报错，可改 latest。若浏览器未授予标签捕获权限，请重新点击工具栏授权，或显式选择 sample。Chrome 采样模式上限 1 fps。
- Firefox auto 或 sample 通过 captureVisibleTab 定时采样当前标签页，最高 8 fps。没有使用原生标签视频流，指定 video 会明确报错。采样模式每次都需要整屏 PNG 编码，实际频率受页面尺寸、浏览器和系统负载影响。对低频 Agent，单次抓图通常更省资源。
- 会话内仅保留最新采集画面和一份已回传参考帧，没有录像文件、音频、历史回放或帧队列。启动后的 REC 标识表示正在采集。有效期 5–600 秒。切换标签、路径变化、共享撤销、连接结束或过期后自动停止。需在前台取帧。最小化、后台节流和未激活窗口会影响更新。
- source 默认为 snapshot，支持不启用持续采集直接使用运动估计。source=latest 或 next 需先启动采集。sequence 是本地采集序号，frame 是客户端画面版本。age_ms 表示读取时距离最近一次本地采样完成的时间，不是端到端延迟。采样帧不等于渲染帧，短暂的过渡状态可能被丢弃。仅对收到的画面判断场景切换。wait_ms 用于等待像素变化，不等于采集帧率。

### 运动估计与画面复用

motion=true 启用无损 PNG 传输和整数像素位移预测。调用者要能保存上一帧并执行复制。没有合成能力的 Agent 建议继续使用默认 JPEG 模式。motion 模式最多约 220 万输出像素。缩放、色彩转换或视频源本身可能改变原始像素，精确性以扩展解码缩放后的画面为准。

1. 为上帧稀疏纹理点建立索引，在本帧变化块内搜索整数平移，通过投票得到最多 12 种候选运动向量。无需页面滚动事件，可用于画布平移、分区反向滚动、浮动面板和局部对象平移。
2. 逐像素验证每个 32×32 目标块，只有全部一致才复用。把相邻同向块合并为最多 64 条复制指令。未命中区域使用原脏矩形算法的行段合并版本回传残差。重复纹理、细小对象、旋转、缩放、亚像素位移、视频噪声等会降低命中率。运动估计只优化传输，不保证减少 CPU 或响应时间。
3. kind=motion 时先冻结 base 对应的旧画布。从该只读副本的 copies[i].src=[sx,sy] 开始复制 dst=[x,y,w,h] 指定宽高，写入新画布的 x,y。再按 patches 列表覆盖 PNG 残差。所有坐标均为参考画布像素，允许纯复制且图片数为零。客户端不能直接在同一张可变画布上按顺序读写。遗漏任何补丁、基线不一致或上下文丢失时，省略 base 重取整帧。
4. 附带 Python 参考接收器 compose.py。可选安装 Pillow 后，使用以下逻辑接入 MCP 客户端。Firefox 集成测试也需要 Pillow。

```python
from compose import FrameCanvas

canvas = FrameCanvas()
async def read_latest(client):
    result = await client.call_tool("browser_visual", {
        "source": "latest", "motion": True, "base": canvas.frame
    })
    if result.isError:
        raise RuntimeError(result.content[0].text)
    return canvas.apply(result.content)
```

### 关键帧策略

key_interval 取 1–600，默认 30。初始帧深度为 0，后续发生变化的输出每帧增加 1，达到间隔则发整帧并重置。1 表示每次变化都发整帧。未请求的采集帧和 unchanged 不推进链。scene_threshold 取 0.1–1.0，默认 0.6，按运动补偿后待发送矩形的面积占比计算，包括矩形合并产生的冗余区域。阈值是工程启发式，不是语义场景识别。

|key_mode|刷新规则|使用建议|
|---|---|---|
|fixed|按间隔重置|需要可预测重建点的回放、测试|
|adaptive|残差覆盖率达阈值或传输开销不划算时重置，无周期上限|切场不规则且客户端长期持有可靠画布|
|hybrid|周期与自适应二者先到即重置|默认，适用于交互式 Agent|

初始请求、缓存不匹配、尺寸或来源变化及传输上限仍可触发重建。reason 为 reset、interval、scene、cost 或 delta。自适应以 post-motion 残差为主，避免把大范围可复用平移误判为切场。成本判断基于补丁编码和复制元数据相对输入截图的估算，ROI 或缩放时不是精确带宽比较。

### 可复测结果

- node motion_test.cjs 包含水平及垂直同时移动、非整块滚动、两个独立方向、50 组带遮挡的随机重建测试，以及三种关键帧策略的模拟。100 个输出帧，第 44 帧大幅切换，间隔 30。固定模式整帧位置为 0、30、60、90；自适应为 0、44；混合为 0、30、44、74。该模拟仅评估触发规则。
- Firefox 测试使用 1280×720 视口和 1000×380 纹理 Canvas，将图像横移 13、下移 19 像素。一次实测复用 307200 像素，PNG 图片 Base64 从 1760664 缩至 243412 字符。接收器合成的 RGB 与随后获取的整帧逐字节一致。该结果只对比同一画面的 PNG 图像载荷，未计 JSON、模型开销和浏览器内部捕获成本。
- Chrome 包的 video_test.py 用 Firefox 中的合成 MediaStream 测试视频消费者，替代 Chrome 扩展消息与标签来源。它不能替代真实 Chrome 上的权限及离屏文档测试。手工测试请在工具栏完成授权后用 backend=video 启动，观察 REC、sequence、latest 和停止后的状态。

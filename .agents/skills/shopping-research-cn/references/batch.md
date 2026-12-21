# 批量找线索，集中复核报价

已知多个京东数字 SKU 时跳到[实选页与原评批读](live.md)，一次核选中版本、页面价、运费、配送和评论，再用本文的 audit.py 核可比实付。已有同款实测不重新找列表。

少量候选直接用表格即可。批量时先用现有工具取公开结果、授权目录或用户提供的表，再集中筛选。脚本只帮助取线索和查错，不能替代对证据和用户需求的判断。

## 怎样减少页面数

1. 先用“品类 + 型号对比/产品系列/参数表/比较试验/横测/选购指南”找一页多款，补“品类 + 用途/价格段 + 代表系列”。观察不同渠道、技术路线与价格带空缺。优先对同一行有具体型号的表，多个转载同源只算一份。平台指南有商业倾向，仅作发现。不要按平台热榜直接排个人榜。
2. 统一型号、地区、代际、影响性能的后缀和版本，分离套装、成色、包装数、配色与店铺。厂号、平台 SKU、商品链接分别保留。没有厂号的日耗按品牌系列、标准规格、条码或包装身份核对。未核同款先分行。原始表保留来源、时间与单位，汇报只看去重行、矛盾和缺口。
3. 按来源批量补参数、独立实测，保留原始条件。对硬条件冲突的款停止核价，若只是来源互相矛盾先查说明书、铭牌或官方兼容表。只给有机会入榜的版本集中查商品使用反馈和报价。一个站点没有新增证据就切换，避免反复开商品页。用户要求全覆盖时列清核到的范围及未核原因。
4. 同次复查复用未变的规格与测试条件，只刷新价格、配送、优惠、商品追评和待核项。保留采集时间，失效优惠只作历史线索。不要保存登录态、完整地址、个人标识或带令牌的链接。

### 低成本的增量更新

对每批记录原始条数、不同版本数、硬条件明确的候选数、核到同版反馈的款数、可比报价数和新增关键证据。未能去重时只报线索数。只把紧凑对照表、证据链接和冲突传给下一步。每个来源保留原始时间，标注未查、查不到、证据冲突、明确不符。目录价不进入实付列。

## 直接运行批量采集

从项目根取得脚本路径后切换到本轮临时目录。安装在其他位置时用本技能实际目录。Python 3.10+。JSON 导入、核价、排序检查、历史汇总只用标准库。HTML 需要 beautifulsoup4，联网另需 requests，依赖版本范围见 [requirements.txt](../scripts/requirements.txt)。先用搜索工具并列找一组公开来源，批量传入 UTF-8 数组 pages.json，替换示例。网址须是已发现的公开 HTTPS 直链，去掉跟踪串和片段，不猜商品编号。

```json
[
  {"id":"dryer","url":"https://dir.jd.com/guide/jd-geo-guide-chui-feng-ji-v1"},
  {"id":"screen","url":"https://detail.zol.com.cn/lcd/pic.html"}
]
```

```powershell
$tools = (Resolve-Path '.agents/skills/shopping-research-cn/scripts').Path
$env:PYTHONUTF8='1'
# 在这里切换到本次数据目录，后续命令沿用 $tools
python -B "$tools/batch.py" pages.json catalog.json --online
python -B "$tools/focus.py" catalog.json --terms HDMI 屏幕尺寸 --limit 6
# 从本次入围行选 key，以下编号仅示范
python -B "$tools/batch.py" catalog.json reviews.json --online --reviews-for zol:2111068 zol:1407436
python -B "$tools/focus.py" catalog.json reviews.json --keys zol:2111068 --terms 黑边 刷新率 接口
```

- **京东**。搜 `site:dir.jd.com/guide/ 品类 规格`，取有型号、价格、特点和商品链接的五列表。入围后批量搜 `site:item.jd.com/product/ "型号" 买家评价`，将找到的多条公开商品链接同样放入新 pages 数组运行。只取买家评价区域。页面推荐商品价绝不能挂到主商品。数字 SKU 与 /product/ 代号不能凭标题自动并号。
- **中关村在线**。搜 `site:detail.zol.com.cn 品类 列表版` 优先用带参数的 pic.html 列表，其次普通大图列表。提取型号、字段、参考价、广告展示价和点评链接。--reviews-for 只访问已在目录发现且编号相符的点评链接。若缺链接，按同型号另查。点评含转载与激励内容，不能直接视为已购。
- **其他来源**。天猫、淘宝、拼多多、抖音商城、苏宁、品牌官网等优先用已有授权导出或页面上可见的多商品表、同版评价列表。站内检索不通就切换公开来源。通过工具从同一批结果提取所需字段并转成下述文件。不依赖未公开接口，不重复访问受限页。其他来源暂不支持本脚本直接联网。鞋类按实选款色、楦型、尺码体系和内衬核对。
- **离线批量输入**。每条来源加 observed（带时区）和 html 或 records 指向本轮目录内的脱敏相对路径，省略 --online。html 支持上述版式和其他页面内的 JSON-LD Product、Offer、review。records 是一个来源的 JSON 数组，例如 `[{"name":"示例款","sku":"A","parameters":{"容量":"1 L"},"reference_cny":"89","feedback":[{"text":"水壶用半年后开关松动","date":"2026-11-21","version":"1 L"}]}]`。同型号不同版本拆行，版本必须来自评价自身，保留日期与来源，缺失留空。只传商品字段，勿传用户名、订单、登录页或联系方式。已核实的交易报价单走 audit.py。
- **节流**。同 URL 一次，最多三域并发，同域串行限速，遇拦截停止该域，连续两次空页或请求失败暂停。仅缓存成功解析的公开线索，默认同目录 60 分钟，原时间保留。--ttl 0 跳过缓存。复查时复用上次的参数表，仅把待更新评价页、争议页放进新批次。公开线索缓存永远不能作为实付复核。错误、空结果、无点评链接都在 sources 标出。文件另存新名。

### 看结果，控制上下文

离线导入允许淘宝、天猫及拼多多的上述商品路径保留数字商品号和一个数字规格号。其他查询参数须去掉。不能把含登录信息、短链接或无法核对的页面地址当作来源。

1. 默认先读 stats。products 按平台标识分组，observations 每条通过从 0 开始的 source 关联 sources 原网页和时间。参数字段和价格按观察计数，listing_groups 不能当独立型号数。不同标识需核对厂号、后缀、配置后人工归并。conflicts 标同标识的数值参考价或同名参数分歧，claims_differ 提醒文字差异，广告另列。没有结构化参数就回原厂或独立测试补齐。
2. 用 focus.py 按指定标识、关键词（任一匹配）和数量取片段，ref 是输入文件序号/源序号。它离线读多个批次，按文本指纹折叠重复片段，不判断可信度。关键词会漏信息，先看主要取舍，再对入围款不加关键词核对，必要时调高 --limit。保留原文件复查全部出处与重复。仅把关键差异、证据和剩余问题交给排序步骤。
3. reviews 是机器筛出的待核片段。按 [反馈规则](review.md) 审读与合并。raw_reviews 是读到的评论节点数，filtered_rows 是粗筛后条数，review_groups 是疑似独立文本组，不能声称为真实买家人数。未核同版的评论不能参与产品评分。整个 batch 输出为 leads_only，绝不作为已核成交事实。
4. 同款同评论号的追评在 occurrences 中保留。focus 的 refs 依次为来源、日期、版本线索，若有第 4 项则它才是该条对应的文本。text_differs、shared 或 truncated 时复查原评。旧结果缺 fingerprint 或分歧原文时重新生成，不从其他规格补内容。

## 通用核价工具

填写前先读[数量、平台链接与榜单字段](decision.md)。quantity、pack_size 为必填。支持多平台报价批量导入。仅对授权、去标识化的数据执行。

`scripts/audit.py` 只用 Python 标准库，审计已整理的国内实物报价。不登录、不联网、不自动判断评论真伪或产品优劣。没有可比报价时直接报告产品结论与缺口。示例完全虚构。

```json
{
  "region":"示例城市","required":["配件齐全"],"max_cny":"200","ttl_minutes":60,
  "targets":[{"id":"A","quantity":1,"pack_size":1,"spec":{"model":"示例 A","version":"国行全新","套装":"含风嘴一套"},"gates":{"配件齐全":"pass"}}],
  "quotes":[
    {"target":"A","quantity":1,"pack_size":1,"variant_verified":true,"spec":{"model":"示例 A","version":"国行全新","套装":"含风嘴一套"},"region":"示例城市","platform":"示例商城","seller":"示例店","sku":"A-01","source":"selected","selected":true,"url":"https://example.org/item","observed":"2026-12-20T10:00:00+08:00","stock":"available","deliverable":true,"currency":"CNY","payable":"179","shipping":"6","mandatory":"0","terms":"public","limited":false}
  ]
}
```

```powershell
$tool = Join-Path $tools 'audit.py'
python -B $tool quotes.json checked.json
# 仅用于旧记录回放。示例应得到 185 元。
python -B $tool quotes.json replay.json --as-of '2026-12-20T10:15:00+08:00'
```

- 输入与输出另存新文件，报价从 1 编号。required 覆盖每个非金额硬要求，没有则 []。gates 只用 pass、unknown、fail，漏填按未知。max_cny 是整单硬上限，无则省略。spec 按任务自定义字符串字段，至少 model 和 version，写足以唯一识别的型号和版本，补数量、容量、套餐、成色等。目标与实选各自独立取证，不能抄目标填报价。详见下方规则。
- 仅在已选中页 selected、已有结算信息 checkout 或获授权的报价 authorized_feed 确认完全符合时写 selected=true。available 表示有货，sold_out 表示明确无货，其他待核。deliverable 取 true、false、null。seller 只用于区分报价来源，无需调查店铺或填写 seller_check。
- payable 为整份目标商品优惠后金额，另加未含的运费 shipping 及必要费用 mandatory，已含或明确免费写 0，未知写 null。terms 取 public、eligible（已确认本人符合）或 pending。限时优惠 limited=true 需带结束时间 ends。默认 60 分钟为复核提醒，非平台有效期。所有时间带时区。
- 每个目标每个平台店铺 SKU 每次观察录一个快照。仅将本次实际能用的最优方案放入核价，其他优惠另列。若只见资格待核价，录 pending。新快照含无货覆盖旧报价，同刻冲突剔除，需复核。错版本、错地区不覆盖正确记录。
- 看 summary 的 exclude、verify_fit、verify_offer、compare 与 rows 的 reasons。只有 compare 可进入购买比较。lowest_row 指可比低价。旧 seller_check 不参与判断，渠道价差按用户指定渠道与可比最低实付计算。observed_total 含被排除的金额，禁止直接按整列取低价。不同目标按用途再比较单位价、长期成本、反馈和匹配度。输出 mode=replay 时禁止宣称当前可买。
- 已获授权的多份报价可用 `python -B $tool quotes.json checked.json --feeds a.json b.json`，每份为与 quotes 同格式的数组，按顺序追加，feeds 标记行号。不能从参考价推算所选实付。明确同地区、规格、平台、店铺和 SKU 已售罄时，即使 selected=false 且金额为空，也会撤销旧价。身份不明、非实选来源不覆盖其他记录。相同快照标 duplicate，事实冲突标 resolve_conflict。

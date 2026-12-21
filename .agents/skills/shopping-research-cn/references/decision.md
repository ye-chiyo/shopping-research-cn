# 购买榜复核与价格观察

从项目根取脚本目录，数据文件放在项目自己的临时目录。Linux 和 macOS 可直接用 Python 3.10+ 加脚本路径。脚本只对录入的数据做一致性检查，不能证明网页真实、判断产品好坏或替用户决定权重。

## 明确数量与来源

按 [报价输入](batch.md) 同时记录 targets 和 quotes。

- 每侧都填 quantity（实际买几件商品）及 pack_size（每件内含多少个比较单位），均为正整数，单件也写 1。选填 unit 时两侧一致。例如买两箱每箱 12 瓶，分别填 2、12、瓶。整单应付除以 24 才是单瓶价。型号规格还应写明每瓶容量，不同容量另按相同体积换算。没有同一单位时禁止直接按单位价排序。已确认同一商品售罄且无法选数量时允许缺失数量。
- 京东用 item.jd.com/编号.html 或 item.m.jd.com/product/编号.html 的完整 HTTPS 链接，去跟踪参数，编号须等于 sku。平台写京东。短链先查最终地址。商品编号、厂号和平台编号分别记录。
- 淘宝用 item.taobao.com/item.htm?id=商品号，天猫用 detail.tmall.com/item.htm?id=商品号，拼多多用 mobile.yangkeduo.com/goods.html?goods_id=商品号。保留用于识别版本的 skuId 或 sku_id 时须与 sku 一致。将商品编号另填 product_id。其他格式先人工核查，不能凭链接猜规格。
- 除京东上述直链外，须另行核实所选版本与链接一致后才填 variant_verified 为 true。其他平台用无查询串的公开 HTTPS 直链，人工核对平台、商品和版本。所有平台始终要求独立核对选中项，未核实保持待核。价格工具不会自动访问淘宝、天猫或拼多多。
- 相同店铺在同批内保持同一名称，不能把两个不同店铺合成一个。运费、安装、必要配件都进整单成本。已知金额为零明确填 0，未知留空。地区只到城市。金额为元，最多两位小数。

## 核对提议的购买顺序

在完整报价输入顶层增加 priorities 和 ranking。前者按重要程度排列，后者为拟推荐的目标 ID，首位为首选。若用户明确给了百分比，可加 weights 对象，键同 priorities，合计 100。不强制量化。每个已排序目标在 targets 中增加以下字段。此示例为虚构片段。

```json
{
  "priorities":["低噪","便携"],
  "ranking":["A"],
  "targets":[
    {
      "id":"A","quantity":1,"pack_size":1,
      "spec":{"model":"示例 A","version":"国行全新","套装":"含风嘴一套"},
      "gates":{"配件齐全":"pass"},
      "evidence":{
        "配件齐全":{"finding":"含指定风嘴","kind":"spec","source":"说明书第 3 页"},
        "低噪":{"finding":"同档同距离比 B 低 3 dB","kind":"test","source":"横测表第 2 行"},
        "便携":{"finding":"含线重 425 g","kind":"test","source":"横测表第 4 行"}
      },
      "reason":"同等干发时间下噪声较低",
      "tradeoff":"不可折叠",
      "switch":"随身包放不下就改选折叠款",
      "feedback":{"state":"gap","reason":"未能找到同版使用反馈"}
    }
  ]
}
```

- 每项硬条件与优先项都要有具体 finding 和可回查 source。kind 用 spec、test、experience、offer 或 inference。硬条件不能仅靠推断。核实刺激性宣传、测量条件、版本和证据独立性。品牌营销不当成独立实测。
- 有同版体验时 feedback 写 state 为 supported、same_variant 为 true，并写 source、version、finding。缺样本时写 gap 和原因。依赖使用体验才能判断的目标加 needs_reviews 为 true。单个案例只描述个案。缺少长期使用证据，不能承诺三年寿命。
- 未列入购买榜的非淘汰项在各自目标写 omit_reason，解释未入选原因。完整适配榜另列待核款。避免把同款不同配色拆成多个名次。
- 运行 `python -B "$tools/decision.py" decision-input.json decision-output.json`。程序从原始报价重新核验，再检查需求证据、遗漏、重复链接、取舍及改选条件。eligible_first 为空时查 issues，不能对外声称脚本已通过本次首选。回放加 --as-of 和带时区时间，回放永远不会批准当前首选。
- check_complete 只表示录入完整。再逐项解释为什么第一名胜过第二名、差价是否值得、价格或权重变化何时会改选。若权重与排名相悖，应当纠正排序或说明冲突，不可编造分数或空填来源。脚本不检验自然语言的真实性或自动打分。

## 复用历史

跨店比价将同一规格、数量和计量单位归到一个 target。一个平台 SKU 对应多个目标、同版重复排名或同刻冲突要先查清。feedback.version 使用已确认与目标 spec.version 相同的规范名称，原始评价标签留在证据材料。示例、模拟和回放数据必须标记 demo、test、simulated 或 replay 为 true，不能作为当前成交依据。--as-of 只用于原始输入的离线重放。不得通过删除标记来获取当前首选。

保留有日期的脱敏原始报价文件，不保存登录、地址、买家个人信息。运行 `python -B "$tools/history.py" day1.json day2.json -o observed.json`。输入仅为已核实的原始报价 JSON，不传回放、演示、测试、采集输出或排名报告。按地区、规格、件数、包装单位、平台、店铺、SKU 和条件分组。仅统计采集时有效的公开整单价，同刻冲突剔除，重复观察折叠。样本最低价须同时写日期范围与样本数。未覆盖全时段的观察不能称为历史最低价，旧价永不代表当前可买。

"""Public discovery data only. No checkout, seller ratings, author profiles or order IDs."""
import hashlib
import json
import re
import unicodedata
from urllib.parse import urljoin, urlsplit

ZOL = "detail.zol.com.cn"
JD = "item.jd.com"
GUIDE = "dir.jd.com"
PATHS = {
    GUIDE: r"/guide/[a-zA-Z0-9_-]+/?",
    JD: r"/product/[\w-]+\.html",
    ZOL: r"/(?:[a-z0-9_-]+/){1,4}(?:[a-z0-9_-]+\.html|\d+/review\.shtml|index\d+\.shtml)?",
}
SERVICE = re.compile(
    r"客服|客诉|售[前后]|店[家铺]|商家|卖家|老板|服务|店主|物流|快递|邮[费寄]|"
    r"发货|送货|配送|签收|收[到货]|到货|送达|包装|外箱|快[递件]|运输|派件|下单|"
    r"退[换货款]|换货|补发|理赔|保修|质保|运费|发票|保价|价保|平台|京东|淘宝|天猫|"
    r"拼多多|苏宁|顺丰|小哥|态度|发错|寄错|以旧换新|售卖|优惠|价格|促销|便宜|贵了|"
    r"性价比|活动|链接|[\w.-]+@|https?://|\d{8,}|微信|手机号|订单|返现|商户|"
    r"咨询|回复|答复|耐心|解答|解惑|购物|买家|发出|到了|换新|到手|用券|国补|"
    r"直播间|划算|便宜|物有所值|好评|五星|做生意|打包|寄来|送来|包裹|快发|隔天到|"
    r"(?:隔日|当日|次日|翌日|当晚|次晨|隔天)达|送得|送的.{0,3}快|送到|派送|送上门|"
    r"delivery|shipping|seller|refund|service|packaging", re.I)
PROMO = re.compile(r"京豆|晒单返|积分奖励|返[现利]|有奖|好评送|复制.{0,6}口令|下单立减|点击购买|全链路|带货|"
                   r"此用户未|系统默认|未填写|没有填写|默认好评|五星好评.{0,5}字|免费试用")
GENERAL = re.compile(r"^(?:还|很|真|非常|挺|蛮|比较|特别|真的|感觉|太|质量|产品|东西|非常的|用着|商品|使用|总体|整体|就是|的|了|呀|啊|哦|棒|好|满意|好评|不错|推荐|值得购买|可以|赞|喜欢|给力|支持|信赖|回购|正品|嘛|呢|靠谱)+$")
FOLLOW = re.compile(r"追评|追加|用了|使用了|用到|[一二两三四五六七八九十半\d]+个?(?:月|年|周|星期|天|公里)")
ISSUE = re.compile(r"缺点|不足|坏|破裂|故障|失灵|松动|异味|烫|吵|刺耳|噪[音声]|漏[光水]|不[太耐稳好]|卡顿|断开|发热|掉色|磨脚|偏[大小]|但是|不过")

def clean(value):
    return "" if value is None else " ".join(str(value).split())

def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()[:20]

def get_text(el, selector):
    tag = el.select_one(selector)
    return clean(tag.get_text(" ", strip=True)) if tag else ""

def price(value):
    m = re.fullmatch(r"[¥￥]?\s*(\d{1,9}(?:\.\d{1,2})?)\s*元?", clean(value).replace(",", ""))
    return m[1] if m and float(m[1]) > 0 else None

def item(key, name, url, params=None, claims="", amount=None, **extra):
    return dict(key=key, name=clean(name)[:180], url=url, parameters=params or {},
                claims=clean(claims)[:350], reference_cny=price(amount), **extra)

def review(text, key, rid="", date="", variant=""):
    # High-recall leads only. Do not transfer page-level specs to a buyer.
    s = clean(text)
    if not s or PROMO.search(s):
        return None
    parts = re.split(r"[，。！？!?,;；\n…]+|(?=不过|但|然而)|\s+(?=\S{2,6}：)", s)
    parts = [p.strip() for p in parts if len(p.strip()) >= 2 and not SERVICE.search(p)
             and not GENERAL.fullmatch(p.strip()) and re.search(r"[\w\u4e00-\u9fff]", p)]
    if not parts:
        return None
    body = "，".join(parts)
    # Keep decimal points, signs and units. Removing all punctuation would
    # conflate e.g. 1.5 kg with 15 kg, or -5°C with 5°C.
    normalized = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", body).casefold()).strip(" ,.。!！?？")
    if len(normalized) < 2:
        return None
    return dict(key=key, fingerprint=digest(normalized), review_id=digest(str(rid)) if rid else None,
                excerpt=body[:600], truncated=len(body)>600, date=clean(date)[:35] or None,
                variant_hint=clean(variant)[:100] or None,
                flags=[k for k, pat in (("duration_hint", FOLLOW), ("inspect", ISSUE)) if pat.search(body)])

def jd_guide(b, products):
    for row in b.select("tr"):
        cells = [clean(td.get_text(" ", strip=True)) for td in row.select("td")]
        a = row.select_one('a[href^="https://item.jd.com/"]')
        if not a or len(cells) != 5 or not cells[1].startswith(("¥","￥")):
            continue
        u = a["href"].split("?")[0]
        m = re.fullmatch(r"https://item\.jd\.com/(\d+)\.html", u)
        if m and cells[0]:
            products.append(item("jd:"+m[1], cells[0], u, claims=cells[2], amount=cells[1]))

def jd_reviews(b, url, products, reviews):
    key = "jd-page:" + url.split("/")[-1][:-5]
    if b.select_one(".comment-root"):
        products.append(item(key, get_text(b, "title"), url))
    for el in b.select(".comment-root li.item"):
        try:
            rid = json.loads(el.get("data-point", "{}")).get("evaluateid")
        except (ValueError, AttributeError):
            rid = ""
        reviews.append(review(get_text(el, ".info"), key, rid))
    # Do not attach the prices of items in 看了又看 to the reviewed listing.

def zol(b, url, products, reviews):
    m = re.fullmatch(r"/\d+/(\d+)/review\.shtml", urlsplit(url).path)
    if m:
        key = "zol:"+m[1]
        if b.select_one(".comments-item"):
            products.append(item(key, get_text(b, "title").split("怎么样")[0].strip("【"), url))
        for el in b.select(".comments-item"):
            tag = el.select_one("[data-review-id]")
            rid = tag.get("data-review-id") if tag else ""
            reviews.append(review(get_text(el, ".words-article"), key, rid, get_text(el, ".date")))
        return
    for el in b.select(".list-box .list-item, #J_PicMode > li"):
        a = el.select_one("h3 a[href]")
        if not a:
            continue
        match = re.fullmatch(r"/[\w-]+/index(\d+)\.shtml", a["href"])
        if not match:
            continue
        sku = match[1]
        params = {get_text(li, "span").rstrip("：:"):clean(li["title"])
                  for li in el.select(".param li[title]") if get_text(li, "span")}
        link = el.select_one('a[href$="/review.shtml"]')
        feedback = None
        if link and re.fullmatch(r"/\d+/"+sku+r"/review\.shtml",link["href"]):
            feedback = urljoin(url, link["href"])
        offers = []
        for ad in el.select(".itemsub-b2c"):
            display = price(get_text(ad, ".red") or ad.get_text(strip=True))
            if display:
                icon = ad.select_one("img[src]")
                domain = urlsplit(ad.get("href","")).hostname or ""
                platform = "京东" if domain.endswith(".jd.com") or (icon and "/jd18." in icon["src"]) else "未核"
                offers.append(dict(platform_hint=platform, display_cny=display))
        name = clean(" ".join(a.find_all(string=True, recursive=False))) or get_text(el,"h3")
        products.append(item("zol:"+sku, name, urljoin(url, a["href"]), params, get_text(a,"span"),
                             get_text(el,".price-type"), feedback_url=feedback, ads=offers))

def many(x):
    return x if isinstance(x,list) else [x]

def walk(x):
    if isinstance(x, list):
        for v in x:
            yield from walk(v)
    if not isinstance(x, dict):
        return
    if "Product" in many(x.get("@type")):
        yield x
    for k in ("@graph","hasVariant","itemListElement","item","mainEntity"):
        yield from walk(x.get(k))

def structured(b, url, products, reviews):
    for tag in b.select('script[type="application/ld+json"]'):
        try:
            doc = json.loads(tag.get_text())
        except (ValueError, RecursionError):
            continue
        for product in walk(doc):
            sku = clean(product.get("sku"))
            name = clean(product.get("name"))
            if not name and not sku:
                continue
            key = ("ld:"+urlsplit(url).netloc+":"+sku if sku else
                   "unbound:"+digest(url)+":"+str(len(products)))
            attrs = {k:clean(product[k]) for k in ("model","color","size","mpn","gtin","weight","material")
                     if product.get(k)}
            for p in many(product.get("additionalProperty")):
                if isinstance(p, dict) and p.get("name") and p.get("value") is not None:
                    attrs[clean(p["name"])] = clean(p["value"]) + clean(p.get("unitText"))
            offers = [o for o in many(product.get("offers")) if isinstance(o,dict)
                      and "Offer" in many(o.get("@type")) and o.get("priceCurrency")=="CNY"
                      and (not o.get("sku") or clean(o["sku"]) == sku)]
            for o in offers or [{}]:
                products.append(item(key, name, url, attrs, amount=o.get("price")))
            for r in many(product.get("review")):
                if isinstance(r, dict):
                    reviews.append(review(r.get("reviewBody"),key,date=r.get("datePublished")))

def parse(url, html):
    from bs4 import BeautifulSoup
    b = BeautifulSoup(html, "html.parser")
    if re.search(r"安全验证|访问过于频繁|请完成验证|访问受限|请求异常|登录验证|Access Denied|Just a moment", 
                 " ".join(b.stripped_strings)[:240], re.I):
        return {"status":"blocked"}
    products, reviews = [], []
    host = urlsplit(url).hostname
    if host == GUIDE:
        jd_guide(b, products)
    elif host == JD:
        jd_reviews(b, url, products, reviews)
    elif host == ZOL:
        zol(b, url, products, reviews)
    if not products and not reviews and host not in PATHS:
        structured(b, url, products, reviews)
    return result(products, reviews)

def result(products, reviews):
    return dict(status="parsed" if products or reviews else "empty", products=products,
                raw_reviews=len(reviews), reviews=[r for r in reviews if r])

def imported(url, data):
    products, reviews = [], []
    for i, row in enumerate(data):
        sku = clean(row.get("sku"))
        key = "import:"+urlsplit(url).netloc+":"+sku if sku else "unbound:"+digest(url)+":"+str(i)
        products.append(item(key,row["name"],url,row.get("parameters"),row.get("claims"),row.get("reference_cny")))
        for r in row.get("feedback",[]):
            reviews.append(review(r["text"],key,r.get("review_id"),r.get("date"),r.get("version")))
    return result(products,reviews)

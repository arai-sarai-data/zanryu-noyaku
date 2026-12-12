"""残留農薬の基準値、国でこんなに違う：農林水産省が公表している「輸出先国・地域の残留農薬基準値」（品目別のExcel）から、
同じ作物・同じ農薬の基準値（ppm）を日本・コーデックス・各国で比べる。"""
import io
import math
import re
import statistics
import unicodedata
from collections import defaultdict

import pandas as pd

from lib import oc

PAGE = "https://www.maff.go.jp/j/shokusan/export/zannou_kisei.html"
COUNTRIES = ["日本", "コーデックス", "香港", "台湾", "韓国", "中国", "シンガポール", "マレーシア", "インドネシア", "タイ", "ベトナム",
             "フィリピン", "インド", "米国", "カナダ", "豪州", "ニュージーランド", "EU", "英国", "ロシア", "アラブ首長国連邦", "UAE", "オーストラリア", "アメリカ"]
ALIAS = {"CODEX": "コーデックス", "Codex": "コーデックス", "コーデックス委員会": "コーデックス", "オーストラリア": "豪州", "アメリカ": "米国",
         "米国(アメリカ)": "米国", "UAE": "アラブ首長国連邦", "欧州連合": "EU", "イギリス": "英国", "NZ": "ニュージーランド"}
EN = {"日本": "Japan", "コーデックス": "Codex", "香港": "Hong Kong", "台湾": "Taiwan", "韓国": "Korea", "中国": "China", "シンガポール": "Singapore",
      "マレーシア": "Malaysia", "インドネシア": "Indonesia", "タイ": "Thailand", "ベトナム": "Vietnam", "フィリピン": "Philippines", "インド": "India",
      "米国": "USA", "カナダ": "Canada", "豪州": "Australia", "ニュージーランド": "New Zealand", "EU": "EU", "英国": "UK", "ロシア": "Russia",
      "アラブ首長国連邦": "UAE"}


def cname(s):
    s = unicodedata.normalize("NFKC", str(s)).replace("\n", "").replace(" ", "")
    s = re.sub(r"[（(].*?[)）]", "", s) if not s.startswith("米国") else "米国"
    s = ALIAS.get(s, s)
    return s if s in EN else None


def val(s):
    t = unicodedata.normalize("NFKC", str(s)).strip()
    m = re.match(r"^[<≦≤]?\s*(\d+(?:\.\d+)?)", t)
    return float(m.group(1)) if m else None


def parse(b, crop):
    out = []
    for sheet, df in pd.read_excel(io.BytesIO(b), sheet_name=None, header=None, dtype=str).items():
        df = df.fillna("")
        hdr = None
        for i in range(min(40, len(df))):
            cols = {}
            for j, v in enumerate(df.iloc[i]):
                c = cname(v)
                if c and c not in cols:
                    cols[c] = j
            if "日本" in cols and len(cols) >= 5:
                hdr = (i, cols)
                break
        if not hdr:
            continue
        i0, cols = hdr
        first = min(cols.values())
        name_col = None
        for j in range(first):
            if any(re.search(r"農薬|有効成分|物質", str(df.iloc[k, j])) for k in range(max(0, i0 - 3), i0 + 3)):
                name_col = j
        if name_col is None:
            name_col = 0
        for k in range(i0 + 1, len(df)):
            name = unicodedata.normalize("NFKC", str(df.iloc[k, name_col])).strip()
            if not name or re.fullmatch(r"[\d.\-\s]+", name) or len(name) > 60:
                continue
            vals = {c: val(df.iloc[k, j]) for c, j in cols.items()}
            # 0.01ppm は多くの国で「個別の基準がないときの一律の値」なので、比較から除く
            vals = {c: v for c, v in vals.items() if v is not None and 0 < v < 1000 and abs(v - 0.01) > 1e-9}
            if len(vals) >= 2:
                out.append({"crop": crop, "pest": re.sub(r"\s+", "", name), "vals": vals})
    return out


def run():
    an = [(u, t) for u, t, b in oc.anchors(PAGE, r"\.xlsx?$")]
    oc.check(len(an) >= 10, "品目別のExcelが見つかりません(%d)" % len(an))
    data = []
    for u, t in an:
        crop = re.sub(r"[（(].*$", "", t).strip() or u.rsplit("/", 1)[-1]
        got = parse(oc.get(u, cache="maff_" + u.rsplit("/", 1)[-1]), crop)
        oc.log(crop, len(got))
        data += got
    oc.check(len(data) > 1000, "基準値の行が少なすぎます(%d)" % len(data))
    rows = []
    for d in data:
        v = d["vals"]
        if len(v) < 3:
            continue
        hi = max(v, key=v.get); lo = min(v, key=v.get)
        r = {"crop": d["crop"], "pest": d["pest"], "ratio": v[hi] / v[lo], "hi": "%s %g" % (hi, v[hi]), "lo": "%s %g" % (lo, v[lo]),
             "jp": v.get("日本"), "codex": v.get("コーデックス"), "n": len(v), "vals": v}
        rows.append(r)
    rows.sort(key=lambda r: (-r["ratio"], r["crop"]))
    # 国ごとの「緩さ」：同じ作物・農薬で、ほかの国の中央値に比べて何倍か（対数の平均）
    lean = defaultdict(list)
    for r in rows:
        for c, x in r["vals"].items():
            others = [y for cc, y in r["vals"].items() if cc != c]
            if len(others) >= 2:
                lean[c].append(math.log10(x / statistics.median(others)))
    countries = sorted([{"country": c, "country_en": EN[c], "lean": 10 ** statistics.mean(v), "higher": sum(1 for x in v if x > 0) / len(v),
                         "lower": sum(1 for x in v if x < 0) / len(v), "n": len(v)} for c, v in lean.items() if len(v) >= 50], key=lambda x: -x["lean"])
    jp_hi = sorted([r for r in rows if r["jp"] and r["jp"] == max(r["vals"].values()) and r["ratio"] > 1], key=lambda r: -r["ratio"])
    jp_lo = sorted([r for r in rows if r["jp"] and r["jp"] == min(r["vals"].values()) and r["ratio"] > 1], key=lambda r: -r["ratio"])
    for r in rows:
        del r["vals"]
    cols = [{"key": "crop", "label": "作物", "label_en": "Crop"}, {"key": "pest", "label": "農薬", "label_en": "Pesticide"},
            {"key": "ratio", "label": "最大÷最小（倍）", "label_en": "Max / min", "type": "num", "fmt": "1", "bar": True},
            {"key": "hi", "label": "最も高い国（ppm）", "label_en": "Highest"}, {"key": "lo", "label": "最も低い国（ppm）", "label_en": "Lowest"},
            {"key": "jp", "label": "日本（ppm）", "label_en": "Japan (ppm)", "type": "num", "fmt": "2"}, {"key": "codex", "label": "国際基準（ppm）", "label_en": "Codex (ppm)", "type": "num", "fmt": "2"}]
    meth = ("農林水産省「輸出先国・地域の残留農薬基準値」の品目別の表から、数値の基準値が3つ以上の国・地域にある農薬と作物の組み合わせを比べました。"
            "『一律基準』や『不検出』などの文字の基準、基準値なし、多くの国で一律の値として使われる0.01ppmは比べていません。表の基準日の値で、その後に改正されている場合があります。")
    meth_en = "From MAFF's tables of MRLs in export destinations, pesticide-crop pairs with numeric MRLs in 3+ jurisdictions. Values as of the table's reference date."
    R = [{"id": "gap", "tab": "差が大きい", "tab_en": "Biggest gaps", "title": "同じ作物・同じ農薬で、国による基準値の差が大きいもの", "title_en": "Largest gaps between countries",
          "rows": rows, "columns": cols, "method": meth, "method_en": meth_en, "share_label": "pest", "share_value": "ratio", "trend": oc.trend(rows, "crop", 100, "件", "件")},
         {"id": "jp-high", "tab": "日本が最も緩い", "tab_en": "Japan highest", "title": "日本の基準値が比べた国の中で最も高い組み合わせ", "title_en": "Japan has the highest limit",
          "rows": jp_hi, "columns": cols, "method": meth, "method_en": meth_en, "share_label": "pest", "share_value": "ratio"},
         {"id": "jp-low", "tab": "日本が最も厳しい", "tab_en": "Japan lowest", "title": "日本の基準値が比べた国の中で最も低い組み合わせ", "title_en": "Japan has the lowest limit",
          "rows": jp_lo, "columns": cols, "method": meth, "method_en": meth_en, "share_label": "pest", "share_value": "ratio"},
         {"id": "country", "tab": "国別の緩さ", "tab_en": "By country", "title": "国・地域別 基準値の高さ（ほかの国の中央値との比）", "title_en": "How lenient is each jurisdiction?",
          "desc": "1より大きいほど、同じ農薬・作物でほかの国より高い（緩い）基準値を置いている傾向。", "rows": countries, "method": meth, "method_en": meth_en,
          "share_label": "country", "share_value": "lean",
          "columns": [{"key": "country", "label": "国・地域", "label_en": "Jurisdiction"}, {"key": "lean", "label": "ほかの国の何倍（平均）", "label_en": "x others (geo-mean)", "type": "num", "fmt": "2", "bar": True},
                      {"key": "higher", "label": "ほかより高い割合", "label_en": "Higher share", "type": "num", "fmt": "pct"},
                      {"key": "lower", "label": "ほかより低い割合", "label_en": "Lower share", "type": "num", "fmt": "pct"}, {"key": "n", "label": "比べた組み合わせ", "label_en": "Pairs", "type": "num"}]}]
    n10 = sum(1 for r in rows if r["ratio"] >= 10)
    meta = {"data_period": "農林水産省の表の基準日時点",
            "headline": "同じ農薬・同じ作物なのに、国によって残ってよい量の上限が10倍以上違う組み合わせが%s件。最大は%s×%sの%s倍。" % (format(n10, ","), rows[0]["pest"], rows[0]["crop"], format(round(rows[0]["ratio"]), ",")),
            "headline_en": "%s pesticide-crop pairs have limits that differ 10x or more between countries." % format(n10, ","),
            "stats": [{"label": "比べた組み合わせ（作物×農薬）", "label_en": "Pairs", "value": len(rows), "unit": "件"},
                      {"label": "国によって10倍以上違う", "label_en": "10x or more apart", "value": sum(1 for r in rows if r["ratio"] >= 10), "unit": "件"},
                      {"label": "日本が最も緩い組み合わせ", "label_en": "Japan highest", "value": len(jp_hi), "unit": "件"}],
            "sources": [{"name": "輸出先国・地域の残留農薬基準値", "org": "農林水産省", "url": PAGE, "license": "政府標準利用規約（第2.0版）"}]}
    search = [{"n": "%s × %s" % (r["pest"], r["crop"]), "s": "最大÷最小 %.1f倍" % r["ratio"], "k": [["高い", r["hi"]], ["低い", r["lo"]], ["日本", "%s" % (r["jp"] if r["jp"] else "—")]]} for r in rows]
    oc.write(meta, R, search=search)


if __name__ == "__main__":
    oc.main(run)

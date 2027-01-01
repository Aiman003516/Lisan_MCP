"""Audit Layer 6 diacritizers (`fast`: nano vs `accurate`: CATT+projection) on modern Arabic prose.

Uses non-classical MSA/narrative/modern sentences (including digits, punctuation, Latin, Quranic brackets,
and modern vocabulary) so we verify behavior outside classical `SadeedDiac-25`.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline.diacritize import CattTashkeel, NeuralTashkeel, _extract_ar_pairs  # noqa: E402
from pipeline.normalize import normalize_plain  # noqa: E402

OUT_JSON = ROOT / "eval" / "tashkeel_modern_audit.json"

MODERN_SENTENCES: list[str] = [
    "أطلقت الشركة نسخة جديدة عام 2026، وحققت مبيعات قياسية.",
    "لم تنتهِ المشكلة بعد، لكن الفريق يعمل بجد لتطوير الخوارزمية.",
    "في صباح هادئ، جلس الطالب أمام حاسوبه ليقرأ الرواية.",
    "قال المدير (2 / 15): يجب تسليم التقرير قبل نهاية الأسبوع.",
    "تُعدّ البرمجة بلغة Rust خيارًا ممتازًا لبناء الخوادم السريعة.",
    "ذهب إبراهيم إلى المدرسة، ثم التقى بأصدقائه في المكتبة العامة.",
    "لا تنسَ مراجعة المراجع العلمية والمصادر الموثوقة قبل النشر.",
    "في عالم اليوم، تتغيّر التقنية بوتيرة أسرع مما يتخيّله الإنسان.",
    "كانت الرياح باردة في المدينة، وأضواء الشوارع تنعكس على المطر.",
    "قرأتُ تسعة آلاف صفحة خلال سنتين من البحث المتواصل.",
    "إنّ كثيرًا من الكتّاب يفضّلون التدقيق الهادئ دون تغيير أسلوبهم.",
    "هل تعتقد أن الذكاء الاصطناعي سيساعد المحررين في ضبط النصوص العربية؟",
    "وصلت الرسالة الإلكترونية إلى https://example.com/report في الساعة 10:30.",
    "تأكّد المؤلّف من سلامة الآية ﴿قُلْ هُوَ اللَّهُ أَحَدٌ﴾ داخل النص.",
    "رسمت الفنانة لوحة رائعة تمزج بين الضوء والظل واللون الأزرق.",
    "لم يستطيعوا الحضور أمس بسبب الأمطار الغزيرة وانقطاع الطرق.",
    "تعمل الأداة محليًا دون اتصال بالإنترنت لحماية خصوصية المؤلفين.",
    "سألتني: كيف أفرّق بين همزة الوصل وهمزة القطع في كتاباتي؟",
    "من الضروري أن يلتزم النظام بقواعد الترقيم العربية، مثل الفاصلة والمنقوطة.",
    "بعد ثلاث ساعات من النقاش، اتفق الجميع على خطة المرحلة القادمة.",
]


def compare_pairs(s_a: str, s_b: str) -> tuple[int, int]:
    pa = _extract_ar_pairs(s_a)
    pb = _extract_ar_pairs(s_b)
    if len(pa) != len(pb):
        return 0, len(pa)
    agree = sum(1 for (_, ma), (_, mb) in zip(pa, pb) if ma == mb)
    return agree, len(pa)


def main() -> None:
    nano = NeuralTashkeel()
    t0 = time.perf_counter()
    nano_res = [nano.diacritize(s, preserve_existing=True) for s in MODERN_SENTENCES]
    nano_ms = (time.perf_counter() - t0) * 1000 / len(MODERN_SENTENCES)

    catt = CattTashkeel()
    t1 = time.perf_counter()
    catt_res = catt.diacritize_batch(MODERN_SENTENCES, batch_size=10, preserve_existing=True)
    catt_ms = (time.perf_counter() - t1) * 1000 / len(MODERN_SENTENCES)

    nano_preserved = sum(1 for s, r in zip(MODERN_SENTENCES, nano_res) if normalize_plain(r["output"]) == normalize_plain(s))
    catt_preserved = sum(1 for s, r in zip(MODERN_SENTENCES, catt_res) if normalize_plain(r["output"]) == normalize_plain(s))
    agree_tot = ar_tot = 0
    samples: list[dict[str, Any]] = []
    for s, rn, rc in zip(MODERN_SENTENCES, nano_res, catt_res):
        ag, tot = compare_pairs(rn["output"], rc["output"])
        agree_tot += ag
        ar_tot += tot
        samples.append({
            "input": s,
            "nano_fast": rn["output"],
            "catt_accurate": rc["output"],
            "letter_agree": round(ag / max(tot, 1), 4),
            "guards_nano": rn["guards_triggered"],
            "guards_catt": rc["guards_triggered"],
        })

    # Verify Quran, URL, Latin, and digits strictly verbatim in both models
    special_checks = {
        "digits_2026": "2026" in catt_res[0]["output"] and "2026" in nano_res[0]["output"],
        "parens_ratio": "(2 / 15)" in catt_res[3]["output"] and "(2 / 15)" in nano_res[3]["output"],
        "latin_rust": "Rust" in catt_res[4]["output"] and "Rust" in nano_res[4]["output"],
        "url_untouched": "https://example.com/report" in catt_res[12]["output"] and "https://example.com/report" in nano_res[12]["output"],
        "quran_untouched": "﴿قُلْ هُوَ اللَّهُ أَحَدٌ﴾" in catt_res[13]["output"] and "﴿قُلْ هُوَ اللَّهُ أَحَدٌ﴾" in nano_res[13]["output"],
    }

    report = {
        "sentences": len(MODERN_SENTENCES),
        "nano_preserved": f"{nano_preserved}/{len(MODERN_SENTENCES)}",
        "catt_preserved": f"{catt_preserved}/{len(MODERN_SENTENCES)}",
        "nano_ms_per_sent": round(nano_ms, 2),
        "catt_ms_per_sent": round(catt_ms, 2),
        "inter_model_letter_agreement": round(agree_tot / max(ar_tot, 1), 4),
        "special_checks": special_checks,
        "all_special_ok": all(special_checks.values()),
        "samples": samples,
    }
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "samples"}, ensure_ascii=False, indent=2))
    print("\n=== FIRST 6 SIDE-BY-SIDE SAMPLES ===")
    for item in samples[:6]:
        print("IN  :", item["input"])
        print("NANO:", item["nano_fast"])
        print("CATT:", item["catt_accurate"])
        print(f"  agree={item['letter_agree']}")


if __name__ == "__main__":
    main()

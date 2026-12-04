"""Human double-annotation toolkit for Judge calibration.

Three subcommands:

  pack      Build a blinded review pack: strips seed labels, shuffles case order and
            stores the case_id -> original mapping in a separate key.json that
            annotators must not see.
  template  (re)write two independent blank label tables (annotator_A / annotator_B)
            plus an adjudication table for resolving disagreements.
  analyze   Score inter-annotator agreement and human-vs-Judge agreement, reusing the
            same binary metrics as the API (accuracy/precision/recall/F1/Cohen kappa).

This tool never invents labels. If any table is incomplete it reports
``awaiting_labels`` / ``awaiting_adjudication`` and refuses to claim a passing
calibration. That is the whole point: two independent humans must fill the tables.
"""
import argparse
import csv
import json
import random
import sys
from collections import Counter
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from agenteval.calibration import binary_scores  # noqa: E402

LABELS = ("passed", "failed", "pending_review")
COLUMNS = ("case_id", "label", "rationale", "annotator", "blinded")
ADJUDICATION_COLUMNS = ("case_id", "label_A", "label_B", "final_label", "arbiter", "rationale")


def _write_csv(path, columns, rows):
    with Path(path).open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def _read_csv(path):
    path = Path(path)
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return {row["case_id"]: row for row in csv.DictReader(handle) if row.get("case_id")}


def _label(table, case_id):
    value = (table.get(case_id, {}).get("label") or "").strip()
    return value if value in LABELS else None


def cmd_pack(args):
    dataset = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    mapping, blinded = {}, []
    for sample in dataset["samples"]:
        case_id = "case-" + uuid4().hex[:10]
        mapping[case_id] = {"case_key": sample["case_key"], "seed_label": sample.get("label")}
        blinded.append({"case_id": case_id, "input": sample.get("input"),
                        "reference": sample.get("reference"), "task": sample.get("task"),
                        "rubric": dataset.get("rubric")})
    rng.shuffle(blinded)
    (out / "blinded_cases.json").write_text(
        json.dumps({"version": dataset.get("version"), "cases": blinded}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    (out / "key.json").write_text(
        json.dumps({"annotation_source": dataset.get("annotation_source"), "map": mapping},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    write_templates(out, [c["case_id"] for c in blinded])
    print(f"pack: {out}  cases={len(blinded)}  (key.json must stay hidden from annotators)")


def write_templates(directory, case_ids):
    directory = Path(directory)
    for who in ("A", "B"):
        rows = [{"case_id": cid, "label": "", "rationale": "", "annotator": f"annotator_{who}",
                 "blinded": "yes"} for cid in case_ids]
        _write_csv(directory / f"annotator_{who}.csv", COLUMNS, rows)
    rows = [{"case_id": cid, "label_A": "", "label_B": "", "final_label": "",
             "arbiter": "", "rationale": ""} for cid in case_ids]
    _write_csv(directory / "adjudication.csv", ADJUDICATION_COLUMNS, rows)


def cmd_template(args):
    pack = Path(args.pack)
    cases = json.loads((pack / "blinded_cases.json").read_text(encoding="utf-8"))["cases"]
    write_templates(pack, [c["case_id"] for c in cases])
    print(f"templates rewritten in {pack} (existing answers were overwritten)")


def cmd_analyze(args):
    pack = Path(args.pack)
    key = json.loads((pack / "key.json").read_text(encoding="utf-8"))
    case_ids = list(key["map"])
    total = len(case_ids)
    a, b = _read_csv(pack / "annotator_A.csv"), _read_csv(pack / "annotator_B.csv")
    adj = _read_csv(pack / "adjudication.csv")
    a_filled = sum(1 for cid in case_ids if _label(a, cid))
    b_filled = sum(1 for cid in case_ids if _label(b, cid))

    both = [cid for cid in case_ids if _label(a, cid) and _label(b, cid)]
    confusion = Counter((_label(a, cid), _label(b, cid)) for cid in both)
    inter = binary_scores(confusion) if both else None
    disagreements = [cid for cid in both if _label(a, cid) != _label(b, cid)]

    resolved, unresolved = {}, []
    for cid in disagreements:
        final = (adj.get(cid, {}).get("final_label") or "").strip()
        if final in LABELS:
            resolved[cid] = final
        else:
            unresolved.append(cid)
    consensus = {cid: _label(a, cid) for cid in both if _label(a, cid) == _label(b, cid)}
    consensus.update(resolved)

    judged = {}
    if args.predictions:
        for row in json.loads(Path(args.predictions).read_text(encoding="utf-8")):
            judged[row["case_key"]] = row
    vs_judge = None
    if judged:
        pairs = Counter()
        for cid, final in consensus.items():
            original = key["map"][cid]["case_key"]
            prediction = judged.get(original)
            if not prediction or prediction.get("grading_status") != "scored":
                continue
            actual = "passed" if prediction.get("passed") else "failed"
            pairs[(final, actual)] += 1
        vs_judge = binary_scores(pairs) if pairs else None

    if a_filled < total or b_filled < total:
        status = "awaiting_labels"
    elif unresolved:
        status = "awaiting_adjudication"
    elif vs_judge is None:
        status = "human_labels_complete_judge_comparison_pending"
    else:
        status = "complete"
    report = {
        "status": status,
        "note": "Human review is only valid when two independent annotators fill both tables. "
                "This report never fabricates labels; awaiting_* means not yet acceptable.",
        "cases_total": total, "filled_A": a_filled, "filled_B": b_filled,
        "coverage_A": a_filled / total if total else 0, "coverage_B": b_filled / total if total else 0,
        "inter_annotator": inter, "disagreements": len(disagreements),
        "resolved_by_arbiter": len(resolved), "unresolved_disagreements": unresolved,
        "human_vs_judge": vs_judge,
        "thresholds": {"target_f1": args.target_f1, "target_kappa": args.target_kappa},
        "meets_target": _meets(vs_judge, args.target_f1, args.target_kappa) if status == "complete" else False,
    }
    output = Path(args.output) if args.output else pack / "calibration_report.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"status={status}  A={a_filled}/{total}  B={b_filled}/{total}  "
          f"disagreements={len(disagreements)}  unresolved={len(unresolved)}  report={output}")
    if status != "complete":
        print("NOT a passing calibration: labels are incomplete or unadjudicated.")


def _meets(vs_judge, target_f1, target_kappa):
    if not vs_judge:
        return False
    f1, kappa = vs_judge.get("f1"), vs_judge.get("cohen_kappa")
    return f1 is not None and kappa is not None and f1 >= target_f1 and kappa >= target_kappa


def main():
    parser = argparse.ArgumentParser(description="Blind double-annotation toolkit for Judge calibration.")
    sub = parser.add_subparsers(dest="command", required=True)
    pack = sub.add_parser("pack", help="build a blinded review pack")
    pack.add_argument("--dataset", default=str(ROOT / "benchmarks/judge_calibration.json"))
    pack.add_argument("--output", required=True)
    pack.add_argument("--seed", type=int, default=20261204)
    pack.set_defaults(func=cmd_pack)
    template = sub.add_parser("template", help="rewrite blank label tables")
    template.add_argument("--pack", required=True)
    template.set_defaults(func=cmd_template)
    analyze = sub.add_parser("analyze", help="score agreement from filled tables")
    analyze.add_argument("--pack", required=True)
    analyze.add_argument("--predictions", help="optional Judge predictions JSON (scored rows)")
    analyze.add_argument("--output")
    analyze.add_argument("--target-f1", type=float, default=0.85)
    analyze.add_argument("--target-kappa", type=float, default=0.75)
    analyze.set_defaults(func=cmd_analyze)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

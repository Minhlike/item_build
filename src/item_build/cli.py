import argparse
import subprocess
import sys
from pathlib import Path

import httpx

from .acquisition import audit, clean_for_review, monitor, snap
from .benchmark import benchmark, benchmark_catalogs, benchmark_progressive
from .compiler import compile_repo
from .coverage import assess_readiness, measure_coverage
from .local_review import build_local_review, source_locations
from .reasoning import Comparison, PurchaseScenario, compare_combat, plan_purchases
from .retrieval import LANES, Repository
from .storage import encode, read, write


def main() -> int:
    parser = argparse.ArgumentParser(prog="item-build")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("ingest", "audit", "enrich", "compile", "validate", "update"):
        commands.add_parser(name)
    commands.choices["enrich"].add_argument("--hero")
    commands.choices["enrich"].add_argument("--source-locations", action="store_true")
    query = commands.add_parser("query")
    query.add_argument("--hero", required=True)
    query.add_argument("--canonical", action="store_true")
    query.add_argument("--local-upstream", action="store_true")
    context = commands.add_parser("context")
    context.add_argument("--hero", required=True)
    context.add_argument("--role", choices=sorted(LANES))
    context.add_argument("--enemies", nargs="*", default=[])
    context.add_argument("--allies", nargs="*")
    context.add_argument("--mode", choices=["hero_preparation", "fast_draft"], default="fast_draft")
    context.add_argument("--include-candidates", action="store_true")
    context.add_argument("--reasoning", action="store_true")
    context.add_argument("--layer", choices=["l1", "l2", "l3"], default="l2")
    for name in ("purchase-plan", "what-if"):
        commands.add_parser(name).add_argument("--input-file", required=True, type=Path)
    commands.add_parser("coverage")
    ready = commands.add_parser("readiness")
    ready.add_argument("--hero", required=True)
    ready.add_argument("--role", choices=sorted(LANES))
    ready.add_argument("--items", nargs="*", default=[])
    ready.add_argument("--enemies", nargs="*", default=[])
    ready.add_argument("--require", action="append", default=[])
    cooldown = commands.add_parser("cooldown")
    cooldown.add_argument("--entity", required=True)
    cooldown.add_argument("--property", required=True)
    cooldown.add_argument("--input", action="append", default=[])
    cooldown.add_argument("--cdr", type=float)
    cooldown.add_argument("--cap", type=float)
    formula = commands.add_parser("formula")
    formula.add_argument("--entity", required=True)
    formula.add_argument("--property", required=True)
    formula.add_argument("--input", action="append", default=[])
    perf = commands.add_parser("benchmark")
    perf.add_argument("--save", action="store_true")
    variant = perf.add_mutually_exclusive_group()
    variant.add_argument("--catalogs", action="store_true")
    variant.add_argument("--reasoning", action="store_true")
    variant.add_argument("--progressive", action="store_true")

    advise = commands.add_parser("advise")
    advise.add_argument("enemies", nargs="*", default=[])
    advise.add_argument("--fast-draft", action="store_true")
    advise.add_argument("--explain", action="store_true")
    advise.add_argument("--allies", nargs="*")
    advise.add_argument("--fed", nargs="*")
    advise.add_argument("--bought", nargs="*", default=[])
    advise.add_argument("--gold", type=int)
    advise.add_argument("--phase", choices=["early", "mid", "late"])
    advise.add_argument("--state", choices=["ahead", "even", "behind"])
    advise.add_argument(
        "--ranker",
        choices=["optimizer", "rule_baseline", "lgbm", "catboost", "mlp", "hybrid"],
        default="optimizer",
    )
    advise.add_argument("--preset")
    advise.add_argument("--json", action="store_true", dest="as_json")

    commands.add_parser("ui")

    train_pilot = commands.add_parser("train-pilot")
    train_pilot.add_argument("--seed", type=int, default=42)
    train_pilot.add_argument("--regenerate", action="store_true")

    eval_engine = commands.add_parser("eval-engine")
    eval_engine.add_argument("--runs", type=int, default=100)

    commands.add_parser("sensitivity")
    ds_d = commands.add_parser("validate-dataset-d")
    ds_d.add_argument("path", type=Path)
    train_v2 = commands.add_parser("train-pilot-v2")
    train_v2.add_argument("--regenerate", action="store_true")
    m2_eval = commands.add_parser("m2-eval")
    m2_eval.add_argument("--passes", type=int, default=3)

    imp_d = commands.add_parser("import-dataset-d")
    imp_d.add_argument("csv_path", type=Path)
    imp_d.add_argument("--out", type=Path, required=True)

    cal = commands.add_parser("calibrate")
    cal.add_argument("dataset_path", type=Path)
    cal.add_argument("--out", type=Path)

    b_exp = commands.add_parser("blind-export")
    b_exp.add_argument("holdout_path", type=Path)
    b_exp.add_argument("--out", type=Path, required=True)

    b_prep = commands.add_parser("blind-prepare")
    b_prep.add_argument("optimizer_path", type=Path)
    b_prep.add_argument("chatgpt_path", type=Path)
    b_prep.add_argument("--out-dir", type=Path, required=True)
    b_prep.add_argument("--key-out", type=Path, default=Path(".local/blind_eval/blind_key.json"))
    b_prep.add_argument("--seed", type=int, default=42)

    b_score = commands.add_parser("blind-score")
    b_score.add_argument("scores_csv", type=Path)
    b_score.add_argument("key_path", type=Path)
    b_score.add_argument("--out", type=Path)
    b_score.add_argument("--seed", type=int, default=42)

    commands.add_parser("v2-ablation")
    commands.add_parser("m7-qa")

    options = parser.parse_args()
    root = options.root.resolve()
    try:
        if options.command == "ui":
            from .engine.gui import launch_gui

            return launch_gui(root)
        if options.command == "advise" and not options.as_json:
            from .engine.service import AdviceRequest, ThaneEngine

            engine = ThaneEngine(root)
            enemies_arg = options.enemies if options.enemies else (["Thane"] if options.preset else [])
            resp = engine.advise(
                AdviceRequest(
                    enemies=enemies_arg,
                    allies=options.allies,
                    fed_enemies=options.fed,
                    bought_items=options.bought,
                    current_gold=options.gold,
                    game_phase=options.phase,
                    match_state=options.state,
                    fast_draft=options.fast_draft,
                    explain=options.explain,
                    ranker=options.ranker,
                    preset=options.preset,
                )
            )
            text = engine.format_text(
                resp, fast_draft=options.fast_draft, explain=options.explain
            )
            sys.stdout.buffer.write((text + "\n").encode("utf-8"))
            return 0
        result = run(root, options)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError, httpx.HTTPError) as error:
        sys.stderr.buffer.write(f"Lỗi: {error}\n".encode())
        return 2
    sys.stdout.buffer.write(encode(result))
    return 0


def run(root: Path, options) -> dict:
    match options.command:
        case "ingest" | "audit":
            manifest, datasets = snap(root)
            clean_for_review(root, datasets)
            build_local_review(root, manifest, datasets)
            return audit(root, manifest, datasets) if options.command == "audit" else manifest
        case "enrich":
            if options.source_locations:
                locations = source_locations(root)
                path = "knowledge/sources/upstream-locations.json"
                write(root / path, encode(locations, compact=True))
                return {"path": path, "sha": locations["sha"]}
            repo = Repository(root)
            if options.hero:
                key = f"heroes/{repo.identify(options.hero)}"
                pack = repo.get(key)
                name = pack["name"]
                return {
                    "canonical": pack["canonical"],
                    "unknown": pack["unknown"],
                    "review_properties": pack["review_properties"],
                    "search_candidates": [
                        f"site:lienquan.garena.vn {name} cập nhật nội tại hồi chiêu",
                        f"{name} Arena of Valor VN skill cooldown patch",
                        f"{name} 傳說對決 技能 冷卻 更新",
                        f"{name} RoV สกิล คูลดาวน์ แพตช์",
                    ],
                    "review_rule": "Nguồn ngoài VN chỉ dùng đối chiếu; cần xác minh tương thích và quyền nguồn.",
                }
            return {
                "coverage": repo.version["coverage"],
                "gaps": repo.version["gaps"],
                "review_queue": "reports/upstream-audit.json",
                "inputs": ["sources/entities", "patches", "overrides"],
            }
        case "compile" | "validate":
            return compile_repo(root, check=options.command == "validate")
        case "update":
            changes = monitor(root)
            pin = read(root / "sources/upstream.json")
            upstream_head = subprocess.check_output(
                ["git", "ls-remote", pin["repository"], "HEAD"], text=True, timeout=30
            ).split()
            if not upstream_head:
                raise ValueError("Upstream không trả về HEAD.")
            upstream_head = upstream_head[0]
            return {
                "upstream_candidate": upstream_head if upstream_head != pin["sha"] else None,
                **changes,
                "compile": compile_repo(root),
                "validate": compile_repo(root, check=True),
            }
        case "query":
            repo = Repository(root)
            hero_id = repo.identify(options.hero)
            result = repo.get(f"heroes/{hero_id}", canonical=options.canonical)
            if options.local_upstream:
                pin = read(root / "sources/upstream.json")["sha"]
                path = root / ".local/review" / pin / "heroes" / f"{hero_id}.json"
                result = {
                    **result,
                    "local_unverified": read(path),
                }
            return result
        case "context":
            return Repository(root).context(
                options.hero,
                options.role,
                options.enemies,
                options.mode,
                include_candidates=options.include_candidates,
                include_reasoning=options.reasoning,
                allies=options.allies,
                layer=options.layer,
            )
        case "coverage":
            return measure_coverage(Repository(root))
        case "readiness":
            return assess_readiness(
                Repository(root),
                options.hero,
                options.role,
                options.items,
                options.enemies,
                options.require,
            )
        case "purchase-plan":
            return plan_purchases(
                Repository(root), PurchaseScenario.model_validate(read(options.input_file))
            )
        case "what-if":
            return compare_combat(
                Comparison.model_validate(read(options.input_file)), Repository(root)
            )
        case "cooldown" | "formula":
            inputs = {}
            for entry in options.input:
                stat, value = entry.split("=", 1)
                inputs[stat] = float(value)
            repo = Repository(root)
            if options.command == "formula":
                return repo.formula(options.entity, options.property, inputs)
            return repo.cooldown(options.entity, options.property, inputs, options.cdr, options.cap)
        case "benchmark":
            if options.progressive:
                result, name = benchmark_progressive(root), "phase4-benchmark.json"
            elif options.catalogs:
                result, name = benchmark_catalogs(root), "catalog-benchmark.json"
            else:
                result = benchmark(root, reasoning=options.reasoning)
                name = "reasoning-benchmark.json" if options.reasoning else "benchmark.json"
            if options.save:
                write(root / "reports" / name, encode(result))
            return result
        case "advise":
            from .engine.service import AdviceRequest, ThaneEngine

            engine = ThaneEngine(root)
            enemies_arg = options.enemies if options.enemies else (["Thane"] if options.preset else [])
            resp = engine.advise(
                AdviceRequest(
                    enemies=enemies_arg,
                    allies=options.allies,
                    fed_enemies=options.fed,
                    bought_items=options.bought,
                    current_gold=options.gold,
                    game_phase=options.phase,
                    match_state=options.state,
                    fast_draft=options.fast_draft,
                    explain=options.explain,
                    ranker=options.ranker,
                    preset=options.preset,
                )
            )
            return resp.model_dump(mode="json")
        case "train-pilot":
            from .engine.ml_pipeline import train_and_evaluate_pilot

            return train_and_evaluate_pilot(
                root, seed=options.seed, regenerate=options.regenerate
            )
        case "eval-engine":
            from .engine.eval_runner import run_engine_evaluation

            return run_engine_evaluation(root, warmup_runs=options.runs)
        case "sensitivity":
            from .engine.sensitivity import run_sensitivity_analysis

            return run_sensitivity_analysis(root)
        case "validate-dataset-d":
            from .engine.dataset_d import validate_dataset_d
            from .engine.knowledge import KnowledgeAdapter

            return validate_dataset_d(options.path, KnowledgeAdapter(root))
        case "train-pilot-v2":
            from .engine.ml_pipeline import train_and_evaluate_pilot_v2

            return train_and_evaluate_pilot_v2(root, regenerate=options.regenerate)
        case "m2-eval":
            from .engine.eval_runner import run_m2_evaluation

            return run_m2_evaluation(root, passes=options.passes)
        case "import-dataset-d":
            from .engine.dataset_d import import_dataset_d_csv
            from .engine.knowledge import KnowledgeAdapter

            return import_dataset_d_csv(options.csv_path, options.out, KnowledgeAdapter(root))
        case "calibrate":
            from .engine.calibration import calibrate_simulator
            from .engine.knowledge import KnowledgeAdapter

            return calibrate_simulator(
                options.dataset_path, KnowledgeAdapter(root), out_report_path=options.out, root=root
            )
        case "blind-export":
            from .engine.blind_eval import export_optimizer_predictions

            return export_optimizer_predictions(options.holdout_path, options.out, root)
        case "blind-prepare":
            from .engine.blind_eval import prepare_blind_packet

            key_out = options.key_out if options.key_out.is_absolute() else root / options.key_out
            return prepare_blind_packet(
                options.optimizer_path,
                options.chatgpt_path,
                options.out_dir,
                key_out_path=key_out,
                root=root,
                seed=options.seed,
            )
        case "blind-score":
            from .engine.blind_eval import score_blind_results

            return score_blind_results(
                options.scores_csv,
                options.key_path,
                out_report_path=options.out,
                seed=options.seed,
            )
        case "v2-ablation":
            from .engine.v2_eval import run_v2_ablation

            return run_v2_ablation(root)
        case "m7-qa":
            from .engine.v2_eval import run_m7_qa

            return run_m7_qa(root)
    raise ValueError("Lệnh không hợp lệ.")


if __name__ == "__main__":
    raise SystemExit(main())

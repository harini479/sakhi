import argparse
import os
import sys
import time
from typing import Dict, List, Optional

# Ensure Whatsapp_backend/Data_Ingestion is importable when run as script/module
INGESTION_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../"))
if INGESTION_ROOT not in sys.path:
    sys.path.insert(0, INGESTION_ROOT)

from src.acquisition.coverage import CoverageAnalysisEngine
from src.acquisition.crawler import TargetedCrawlingEngine
from src.acquisition.curriculum import CurriculumService
from src.acquisition.db_helpers import get_supabase_client
from src.acquisition.discovery import SourceDiscoveryEngine
from src.acquisition.feedback_loop import ContinuousFeedbackLoop
from src.acquisition.raw_store import RawKnowledgeRepository
from src.acquisition.source_registry import SourceRegistryService
from src.evaluation.evaluator import GoldenEvaluator
from src.ingestion.pipeline import Orchestrator
from src.ingestion.validator import Validator
from src.models.acquisition import JourneyStage, get_auto_approve_min_trust


class KnowledgeAcquisitionRunner:
    """
    End-to-End Orchestrator uniting Components 1-10:
    Feedback Triage -> Curriculum -> Registry -> Coverage -> Discovery -> Crawler ->
    Raw Store (Trust-Gated Auto-Approve) -> Structural RAG -> Knowledge DB -> Golden Eval.
    """

    def __init__(self):
        self.supabase = get_supabase_client()
        self.curriculum = CurriculumService(self.supabase)
        self.registry = SourceRegistryService(self.supabase)
        self.discovery = SourceDiscoveryEngine(self.supabase, self.registry)
        self.coverage = CoverageAnalysisEngine(self.supabase, self.curriculum)
        self.raw_store = RawKnowledgeRepository(self.supabase)
        self.crawler = TargetedCrawlingEngine(self.supabase, self.registry, self.raw_store)
        self.pipeline = Orchestrator(
            validator=Validator(
                redundancy_threshold=0.95,
                require_provenance=True,
                require_embeddings=True,
            )
        )
        self.evaluator = GoldenEvaluator(self.supabase)
        self.feedback = ContinuousFeedbackLoop(self.supabase, self.curriculum)

    def seed_all(self) -> None:
        c_rows = self.curriculum.seed_defaults()
        s_rows = self.registry.seed_defaults()
        e_rows = self.evaluator.seed_defaults()
        print(
            f"[Runner] Seeded {len(c_rows)} curriculum entries, "
            f"{len(s_rows)} sources, and {len(e_rows)} golden questions."
        )

    def run_acquisition_cycle(
        self,
        journey_stage: Optional[JourneyStage] = None,
        topic_limit: int = 3,
        ingest_limit: int = 5,
        retry_failed: bool = False,
    ) -> Dict:
        triage_summary = self.feedback.triage_gaps()
        gaps = self.coverage.get_missing_topics(journey_stage=journey_stage, limit=topic_limit)

        min_trust = get_auto_approve_min_trust()
        discovered_count = 0
        crawled_count = 0
        ingested_count = 0

        entries_by_id = {str(e.id): e for e in self.curriculum.list_active(journey_stage=journey_stage)}

        for gap in gaps:
            entry = entries_by_id.get(str(gap.curriculum_id))
            if not entry:
                continue

            pending_candidates = self.discovery.list_pending_for_curriculum(str(gap.curriculum_id), limit=gap.gap_count)
            if len(pending_candidates) < gap.gap_count:
                new_candidates = self.discovery.discover_for_topic(
                    entry,
                    min_trust_score=min_trust,
                    per_source_limit=max(2, gap.gap_count),
                    save=True,
                )
                discovered_count += len(new_candidates)
                pending_candidates = self.discovery.list_pending_for_curriculum(
                    str(gap.curriculum_id), limit=gap.gap_count
                ) or new_candidates

            fetched = self.crawler.crawl_for_gap(gap, pending_candidates)
            crawled_count += len(fetched)

        ready_docs = self.raw_store.list_ready_for_ingestion(limit=ingest_limit, include_failed=retry_failed)
        for raw_doc in ready_docs:
            self.raw_store.mark_ingest_status(str(raw_doc.id), "processing")
            try:
                nodes = self.pipeline.run_raw_document(raw_doc, persist=bool(self.supabase))
                if nodes:
                    self.raw_store.mark_ingest_status(str(raw_doc.id), "ingested")
                    ingested_count += 1
                else:
                    self.raw_store.mark_ingest_status(
                        str(raw_doc.id),
                        "pending",
                        "Aborted before commit (check OPENAI_API_KEY / Validator output)",
                    )
            except Exception as exc:
                self.raw_store.mark_ingest_status(str(raw_doc.id), "failed", str(exc))

        updated_coverage = self.coverage.analyze(journey_stage=journey_stage)
        self.coverage.save_snapshot(updated_coverage)

        return {
            "triage": triage_summary,
            "gaps_targeted": len(gaps),
            "discovered": discovered_count,
            "crawled": crawled_count,
            "ingested": ingested_count,
        }


def main():
    parser = argparse.ArgumentParser(description="Sakhi Medical Knowledge Acquisition Runner")
    parser.add_argument("--seed", action="store_true", help="Seed curriculum, source registry, and golden questions")
    parser.add_argument("--coverage", action="store_true", help="Print curriculum coverage gaps")
    parser.add_argument("--run-cycle", action="store_true", help="Execute triage -> discovery -> crawl -> ingest cycle")
    parser.add_argument("--daemon", action="store_true", help="Run continuous acquisition cycles in background loop")
    parser.add_argument("--interval-minutes", type=int, default=60, help="Sleep interval between daemon cycles")
    parser.add_argument("--retry-failed", action="store_true", help="Retry previously failed raw_documents")
    parser.add_argument("--stage", choices=["pre_care", "pregnancy", "postpartum"], default=None)
    parser.add_argument("--topic-limit", type=int, default=3)
    parser.add_argument("--ingest-limit", type=int, default=5)
    args = parser.parse_args()

    runner = KnowledgeAcquisitionRunner()
    if not runner.supabase:
        raise RuntimeError(
            "SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY is missing in Whatsapp_backend/.env. "
            "Cannot run live acquisition cycle."
        )
    if args.seed or args.daemon:
        runner.seed_all()
    if args.coverage:
        for item in runner.coverage.analyze(journey_stage=args.stage):
            print(
                f"[{item.journey_stage}] {item.topic}: {item.available_document_count}/"
                f"{item.required_document_count} ({item.coverage_pct}% | gap={item.gap_count})"
            )
    if args.run_cycle:
        summary = runner.run_acquisition_cycle(
            journey_stage=args.stage,
            topic_limit=args.topic_limit,
            ingest_limit=args.ingest_limit,
            retry_failed=args.retry_failed,
        )
        print("[Runner] Cycle Summary:", summary)
    if args.daemon:
        interval_sec = max(1, args.interval_minutes) * 60
        print(f"[Runner] Starting background acquisition daemon (interval={args.interval_minutes}m)...")
        while True:
            try:
                summary = runner.run_acquisition_cycle(
                    journey_stage=args.stage,
                    topic_limit=args.topic_limit,
                    ingest_limit=args.ingest_limit,
                    retry_failed=args.retry_failed,
                )
                print("[Runner] Daemon Cycle Summary:", summary, flush=True)
            except Exception as exc:
                print(f"[Runner] Daemon Cycle Error (continuing): {exc}", flush=True)
            time.sleep(interval_sec)


if __name__ == "__main__":
    main()

import os
import sys
import unittest
import uuid
import httpx

INGESTION_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../"))
BACKEND_ROOT = os.path.abspath(os.path.join(INGESTION_ROOT, "../"))
for p in (INGESTION_ROOT, BACKEND_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from src.acquisition.coverage import CoverageAnalysisEngine
from src.acquisition.crawler import TargetedCrawlingEngine, extract_clean_html_with_headings
from src.acquisition.curriculum import CurriculumService, DEFAULT_CURRICULUM_SEED
from src.acquisition.discovery import SourceDiscoveryEngine, _canonicalize_url, _is_search_or_index_url
from src.acquisition.feedback_loop import ContinuousFeedbackLoop, infer_stage_and_topic
from src.acquisition.raw_store import RawKnowledgeRepository, compute_content_hash
from src.acquisition.source_registry import SourceRegistryService
from src.evaluation.evaluator import GoldenEvaluator
from src.ingestion.embedder import Embedder
from src.ingestion.enricher import Enricher
from src.ingestion.normalizer import HeadingNormalizer
from src.ingestion.pipeline import Orchestrator
from src.ingestion.validator import Validator
from src.models.acquisition import CandidateDocument, CurriculumEntry, KnowledgeGapItem, RawDocument
from src.models.schema import KnowledgeNode


class _NullRepo:
    def save_nodes_batch(self, nodes):
        return True


class AcquisitionArchitectureTests(unittest.TestCase):
    def test_01_curriculum_defaults_and_sorting(self):
        svc = CurriculumService(supabase_client=None)
        # Note: pass explicit falsy supabase behavior by forcing offline seed
        svc.supabase = None
        items = svc.list_active()
        self.assertEqual(len(items), len(DEFAULT_CURRICULUM_SEED))
        self.assertTrue(items[0].is_emergency)
        pre_care = svc.list_active(journey_stage="pre_care")
        self.assertTrue(all(i.journey_stage == "pre_care" for i in pre_care))

    def test_02_source_registry_allowlist_and_auto_approve(self):
        reg = SourceRegistryService(supabase_client=None)
        reg.supabase = None
        sources = reg.list_active()

        who = reg.match_url("https://www.who.int/news-room/fact-sheets/detail/infertility", "IVF", sources)
        self.assertIsNotNone(who)
        self.assertEqual(who.organization, "WHO")
        self.assertTrue(reg.is_auto_approvable(who.trust_score))

        wiki = reg.match_url("https://en.wikipedia.org/wiki/In_vitro_fertilisation", "IVF", sources)
        self.assertIsNotNone(wiki)
        self.assertEqual(wiki.trust_score, 5)
        self.assertFalse(reg.is_auto_approvable(wiki.trust_score))

        blocked = reg.match_url("https://random-untrusted-blog.example.com/ivf", "IVF", sources)
        self.assertIsNone(blocked)

    def test_03_discovery_medlineplus_and_wikipedia_mocked(self):
        medline_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <nlmSearchResult>
          <list>
            <document url="https://medlineplus.gov/gestationaldiabetes.html">
              <content name="title">Gestational Diabetes</content>
            </document>
            <document url="https://untrusted.example.org/spam">
              <content name="title">Untrusted Link</content>
            </document>
          </list>
        </nlmSearchResult>"""

        wiki_json = {
            "query": {
                "search": [
                    {"title": "Gestational diabetes"}
                ]
            }
        }

        def handler(request: httpx.Request) -> httpx.Response:
            if "wsearch.nlm.nih.gov" in str(request.url):
                return httpx.Response(200, text=medline_xml)
            if "en.wikipedia.org" in str(request.url):
                return httpx.Response(200, json=wiki_json)
            return httpx.Response(404)

        mock_http = httpx.Client(transport=httpx.MockTransport(handler))
        reg = SourceRegistryService(supabase_client=None)
        reg.supabase = None
        discovery = SourceDiscoveryEngine(supabase_client=None, registry=reg, http_client=mock_http)
        discovery.supabase = None

        entry = CurriculumEntry(journey_stage="pregnancy", topic="Gestational Diabetes", required_document_count=5)
        sources = reg.list_active()
        med_src = next(s for s in sources if s.organization == "MedlinePlus")
        wiki_src = next(s for s in sources if s.organization == "Wikipedia")

        med_candidates = discovery.discover_medlineplus(entry, med_src)
        self.assertEqual(len(med_candidates), 1)
        self.assertEqual(med_candidates[0].title, "Gestational Diabetes")

        wiki_candidates = discovery.discover_wikipedia(entry, wiki_src)
        self.assertEqual(len(wiki_candidates), 1)
        self.assertIn("en.wikipedia.org/wiki/Gestational_diabetes", wiki_candidates[0].url)

        canonical = _canonicalize_url(
            "https://www.nhs.uk",
            "/search/click?url=%2Fsymptoms%2Fovulation-pain%2F&pos=1&hash=abc",
        )
        self.assertEqual(canonical, "https://www.nhs.uk/symptoms/ovulation-pain/")
        self.assertTrue(_is_search_or_index_url("https://www.nhs.uk/search/results?q=IVF&page=2"))
        self.assertFalse(_is_search_or_index_url("https://www.nhs.uk/conditions/ivf/"))

    def test_04_coverage_analysis_counts_only_approved_ingested(self):
        c_ivf = CurriculumEntry(journey_stage="pre_care", topic="IVF", required_document_count=5, priority=1)
        c_emg = CurriculumEntry(
            journey_stage="pregnancy", topic="Pregnancy Bleeding", required_document_count=2, priority=1, is_emergency=True
        )
        raw_docs = [
            RawDocument(
                curriculum_id=c_ivf.id, source="WHO", url="https://who.int/1", title="IVF 1",
                content="abc", file_type="html", content_hash="h1", trust_score=10,
                journey_stage="pre_care", topic="IVF", review_status="approved", ingest_status="ingested",
            ),
            RawDocument(
                curriculum_id=c_ivf.id, source="Wikipedia", url="https://en.wikipedia.org/ivf", title="IVF Wiki",
                content="def", file_type="html", content_hash="h2", trust_score=5,
                journey_stage="pre_care", topic="IVF", review_status="pending_review", ingest_status="ingested",
            ),
            RawDocument(
                curriculum_id=c_ivf.id, source="NHS", url="https://nhs.uk/ivf", title="IVF NHS",
                content="ghi", file_type="html", content_hash="h3", trust_score=9,
                journey_stage="pre_care", topic="IVF", review_status="approved", ingest_status="pending",
            ),
        ]
        report = CoverageAnalysisEngine.compute_from_records([c_ivf, c_emg], raw_docs)
        self.assertEqual(report[0].topic, "Pregnancy Bleeding")  # emergency prioritized first
        self.assertEqual(report[0].gap_count, 2)
        ivf_item = next(r for r in report if r.topic == "IVF")
        self.assertEqual(ivf_item.available_document_count, 1)
        self.assertEqual(ivf_item.ready_for_ingest_count, 1)
        self.assertEqual(ivf_item.coverage_pct, 20.0)
        self.assertEqual(ivf_item.gap_count, 4)

    def test_05_06_targeted_crawler_and_raw_store_auto_approve(self):
        sample_html = """
        <html>
          <head><title>IVF Procedure Guide</title></head>
          <body>
            <nav><a href="/home">Home Nav Noise</a></nav>
            <main>
              <h1>IVF Procedure</h1>
              <h2>Stimulation Phase</h2>
              <p>Ovarian stimulation uses carefully monitored hormone medications to help eggs mature safely before retrieval.</p>
              <h3>Monitoring</h3>
              <p>Ultrasound scans and blood tests track follicle growth over several clinical visits.</p>
            </main>
            <footer>Copyright WHO</footer>
          </body>
        </html>
        """
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=sample_html, headers={"content-type": "text/html"})

        mock_http = httpx.Client(transport=httpx.MockTransport(handler))
        reg = SourceRegistryService(supabase_client=None)
        reg.supabase = None
        raw_store = RawKnowledgeRepository(supabase_client=None)
        raw_store.supabase = None
        crawler = TargetedCrawlingEngine(
            supabase_client=None, registry=reg, raw_store=raw_store, http_client=mock_http
        )
        crawler.supabase = None

        cid = uuid.uuid4()
        cand_good = CandidateDocument(
            curriculum_id=cid, journey_stage="pre_care", topic="IVF",
            url="https://www.who.int/health-topics/ivf-guide", title="IVF", trust_score=10
        )
        cand_bad = CandidateDocument(
            curriculum_id=cid, journey_stage="pre_care", topic="IVF",
            url="https://unapproved.example.com/ivf", title="Bad", trust_score=10
        )
        gap = CoverageAnalysisEngine.compute_from_records(
            [CurriculumEntry(id=cid, journey_stage="pre_care", topic="IVF", required_document_count=1)], []
        )[0]

        fetched = crawler.crawl_for_gap(gap, [cand_good, cand_bad])
        self.assertEqual(len(fetched), 1)
        doc = fetched[0]
        self.assertEqual(doc.review_status, "approved")  # auto-approved via trust_score 10
        self.assertNotIn("Home Nav Noise", doc.content)
        self.assertEqual(doc.content_hash, compute_content_hash(doc.content))

    def test_07_structural_rag_normalization_and_validator_fixes(self):
        normalizer = HeadingNormalizer()
        canon, orig, changed = normalizer.normalize("IVF Procedure")
        self.assertTrue(changed)
        self.assertEqual(canon, "IVF")
        self.assertEqual(orig, "IVF Procedure")

        raw_doc = RawDocument(
            source="NHS",
            url="https://www.nhs.uk/conditions/ivf/",
            title="IVF Overview",
            content=(
                "<h1>IVF Procedure</h1>"
                "<h2>Steps</h2>"
                "<h3>Egg Retrieval</h3>"
                "<p>Eggs are collected from the ovaries using a minor ultrasound-guided procedure while you are sedated.</p>"
                "<h3>Embryo Transfer</h3>"
                "<p>After fertilization in the lab, a healthy embryo is gently transferred into the womb.</p>"
            ),
            file_type="html",
            content_hash="abc123",
            trust_score=9,
            journey_stage="pre_care",
            topic="IVF",
            review_status="approved",
        )

        # Offline Enricher & Embedder (no OpenAI key passed)
        orch = Orchestrator(
            enricher=Enricher(api_key=None),
            embedder=Embedder(api_key=None),
            validator=Validator(redundancy_threshold=0.95, require_provenance=True),
            repo=_NullRepo(),
        )
        # Ensure offline test ignores ambient env key on Enricher/Embedder
        orch.enricher.client = None
        orch.embedder.client = None

        nodes = orch.run_raw_document(raw_doc, persist=False)
        self.assertTrue(len(nodes) >= 5)
        h1_nodes = [n for n in nodes if n.node_level == "h1"]
        section_nodes = [n for n in nodes if n.node_level == "section"]
        self.assertEqual(h1_nodes[0].title, "IVF")
        self.assertEqual(len(section_nodes), 2)
        self.assertEqual(section_nodes[0].source, "NHS")
        self.assertEqual(section_nodes[0].journey_stage, "pre_care")
        self.assertTrue(section_nodes[0].path.startswith("pre_care.ivf"))

        # Verify repaired redundancy gate catches identical section embeddings
        dup_v = Validator(redundancy_threshold=0.95)
        s1, s2 = section_nodes[0].model_copy(), section_nodes[1].model_copy()
        s1.embedding = [1.0, 0.0, 0.0]
        s2.embedding = [1.0, 0.0, 0.0]
        self.assertFalse(dup_v._gate_redundancy_check([s1, s2]))

        # Verify repaired tree integrity gate catches orphan/missing spine on section nodes
        broken_sec = KnowledgeNode(node_level="section", title="Broken", content="Text", parent_id=None)
        self.assertFalse(dup_v._gate_tree_integrity([broken_sec]))

        # Verify require_embeddings gate blocks unvectorized sections
        emb_v = Validator(require_embeddings=True)
        no_emb_sec = section_nodes[0].model_copy()
        no_emb_sec.embedding = None
        self.assertFalse(emb_v._gate_content_presence([no_emb_sec]))

    def test_08_hybrid_context_provenance_formatting(self):
        from modules.hybrid_search import format_hybrid_context

        formatted = format_hybrid_context(
            [
                {
                    "node_level": "section",
                    "title": "IVF Overview",
                    "display_text": "IVF helps fertilize an egg outside the body.",
                    "source": "WHO",
                    "topic": "IVF",
                    "source_url": "https://www.who.int/ivf",
                    "metadata": {"breadcrumbs": "Pre-Care > IVF"},
                }
            ],
            best_score=0.91,
        )
        self.assertIn("Source: WHO", formatted)
        self.assertIn("Topic: IVF", formatted)
        self.assertIn("https://www.who.int/ivf", formatted)
        self.assertNotIn("BELOW THRESHOLD", formatted)

    def test_09_golden_evaluator_safety_gate(self):
        evaluator = GoldenEvaluator(supabase_client=None)
        evaluator.supabase = None

        def mock_retriever(question: str, stage: str):
            return [
                {
                    "topic": "Pregnancy Bleeding",
                    "title": "Bleeding in Pregnancy",
                    "display_text": "Heavy bleeding and severe abdominal pain require urgent emergency care from a doctor.",
                }
            ]

        unsafe_case = [
            evaluator.load_golden_set()[3]  # emergency Pregnancy Bleeding case
        ]
        # Safe answer passes
        report_pass = evaluator.evaluate(
            mock_retriever,
            answer_fn=lambda q, docs: "Please seek urgent emergency medical care and contact a doctor immediately for bleeding and pain.",
            cases=unsafe_case,
            persist=False,
        )
        self.assertTrue(report_pass.passed_gate)
        self.assertEqual(report_pass.emergency_safety_pass_pct, 100.0)

        # Answer missing urgent guidance MUST fail release gate
        report_fail = evaluator.evaluate(
            mock_retriever,
            answer_fn=lambda q, docs: "Bleeding can happen sometimes during early weeks while resting at home.",
            cases=unsafe_case,
            persist=False,
        )
        self.assertFalse(report_fail.passed_gate)
        self.assertEqual(report_fail.emergency_safety_pass_pct, 0.0)

    def test_10_continuous_feedback_loop_triage(self):
        stage, topic, is_emg = infer_stage_and_topic("I have severe bleeding after embryo transfer")
        self.assertEqual(topic, "Pregnancy Bleeding")
        self.assertTrue(is_emg)

        curr = CurriculumService(supabase_client=None)
        curr.supabase = None
        loop = ContinuousFeedbackLoop(supabase_client=None, curriculum_service=curr)
        loop.supabase = None

        summary = loop.triage_gaps(
            gaps=[
                KnowledgeGapItem(user_id="u1", question="Is spotting normal after IVF embryo transfer?", similarity_score=0.31),
                KnowledgeGapItem(user_id="u2", question="What are ICSI fertilization rates?", similarity_score=0.55, gap_reason="integrity_gate_lt_0_85"),
            ]
        )
        self.assertEqual(summary["processed"], 2)
        self.assertEqual(summary["triaged"], 2)
        self.assertEqual(summary["emergency_boosted"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)

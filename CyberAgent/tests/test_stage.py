"""Where the work stands is said the same way everywhere: the stage, and where it leads.

The flow is built to end on a real robot, and today the robot side runs in simulation. A surface says that, in the
words of `vocab.STAGE`. It does not describe itself by what it is not.
"""
import unittest
from pathlib import Path

from cyberstudio import vocab
from cyberstudio.paths import WEB_ROOT
from cyberstudio.play.level import load_level

PACKAGE = Path(__file__).resolve().parents[1]
REPO = PACKAGE.parent

# Phrases that describe the work by what it is not.
OLD = ("NO REAL ROBOT", "Simulation only", "simulation only", "Everything is simulation", "Everything here is simulation",
       "Everything it shows is simulation", "NOT REAL HARDWARE", "Not real hardware", "ran on a real hand", "No real hand",
       "no real hand", "not a real hand", "moves a real robot", "real robot is moving", "What this is not", "Never run on a real hand")

# Files whose bytes are hashed into a certificate, so their sentences stay as written, and the two files that hold
# those sentences in order to replace them where they are shown.
KEPT = {
    PACKAGE / "cyberstudio" / "engine.py",
    PACKAGE / "cyberstudio" / "vocab.py",
    PACKAGE / "cyberstudio" / "web" / "assets" / "vocab.js",
    PACKAGE / "tools" / "pipeline" / "level.py",
}


def texts():
    """Every file a person or an agent reads: the screens, the program, the skills, the manifests and the documents."""
    found = []
    for folder, patterns in (
        (PACKAGE / "cyberstudio", ("**/*.py", "web/*.html", "web/assets/*.js", "web/assets/physics/live/*.js")),
        (PACKAGE / "skills", ("**/*.md",)), (PACKAGE / "packaging", ("*.py", "*.md", "*.sh")), (PACKAGE / "tools", ("**/*.py",)),
        (PACKAGE, ("*.md", "*.json", ".claude-plugin/*.json", ".codex-plugin/*.json")),
        (REPO, ("*.md", ".claude-plugin/*.json", ".agents/plugins/*.json")), (PACKAGE / "tests" / "fixtures", ("**/*.json",)),
        (REPO / "docs", ("*.md", "manual/pages/**/*.md", "manual/*.md", "manual/*.py")),
    ):
        for pattern in patterns:
            found += [path for path in folder.glob(pattern) if path.is_file() and path not in KEPT]
    return sorted(set(found))


class StageTests(unittest.TestCase):
    def test_no_surface_describes_itself_by_what_it_is_not(self):
        files = texts()
        self.assertGreater(len(files), 100)
        said = []
        for path in files:
            text = path.read_text(encoding="utf-8", errors="replace")
            said += [f"{path.relative_to(REPO)}: {phrase}" for phrase in OLD if phrase in text]
        self.assertEqual(said, [])

    def test_the_stage_is_one_set_of_words_with_where_it_leads(self):
        stage = vocab.STAGE
        self.assertEqual(stage["label"], f"{stage['now']} · {stage['next']}")
        self.assertIn("SIMULATION", stage["now"])
        self.assertIn("REAL ROBOT", stage["next"])
        self.assertIn("simulation", stage["say"])
        self.assertIn("real robot", stage["say"])
        self.assertEqual(vocab.document()["stage"], stage)

    def test_the_screens_that_show_the_stage_take_it_from_the_shared_words(self):
        shown = [page.name for page in sorted(WEB_ROOT.glob("*.html")) if "{ kind: 'stage' }" in page.read_text(encoding="utf-8")]
        self.assertEqual(shown, ["eval.html", "home.html", "mimic.html"])
        # The memory view shows research notes, not a stage verdict.
        memory = (WEB_ROOT / "memory.html").read_text(encoding="utf-8")
        self.assertIn("Flow.header('memory', { kind:'none', text:'RESEARCH NOTES' })", memory)
        for name in [*shown, "memory.html"]:
            self.assertIn('<script src="/assets/vocab.js"></script>', (WEB_ROOT / name).read_text(encoding="utf-8"), name)
        flow = (WEB_ROOT / "assets" / "flow.js").read_text(encoding="utf-8")
        # The compact badge shows the current stage. Its tooltip still
        # explains both the current stage and the next real-robot step.
        self.assertIn("badge.kind === 'stage'", flow)
        self.assertIn("title: Vocab.stage.say", flow)
        self.assertIn("text: 'SIMULATION'", flow)
        words = (WEB_ROOT / "assets" / "vocab.js").read_text(encoding="utf-8")
        for field in ("now", "next", "say"):
            self.assertIn(f'"{field}": "{vocab.STAGE[field]}"', words)

    def test_a_sentence_of_a_level_file_is_shown_in_todays_words(self):
        doc = load_level(None).doc
        # The level file is hashed into every certificate, so it still holds the sentence as it was written.
        self.assertIn("Simulation only", doc["limits"][0])
        shown = [vocab.said(text) for text in doc["limits"]] + [vocab.said(doc["evidence_meaning"])]
        self.assertTrue(all(phrase not in text for text in shown for phrase in OLD), shown)
        self.assertIn("Runs in simulation today. The real hand is the step this is built for.", shown[0])
        self.assertTrue(shown[-1].endswith("In simulation."))
        # Nothing else in a sentence changes.
        self.assertEqual(vocab.said("The mass of the piece is assumed."), "The mass of the piece is assumed.")


if __name__ == "__main__":
    unittest.main()

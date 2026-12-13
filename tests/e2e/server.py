"""The real application with test doubles for the models, for the end-to-end tests.

    python tests/e2e/server.py <port>

Every start begins with an empty library in a temporary folder.
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

import uvicorn

from app.config import Settings
from app.container import Container
from app.main import create_app
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.fake_llm import FakeLLM


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="localmind-e2e-", ignore_cleanup_errors=True) as folder:
        llm = FakeLLM()
        llm.delay = 0.02  # slow enough to see an answer grow
        container = Container(
            Settings(_env_file=None, data_dir=Path(folder), ollama_base_url="http://127.0.0.1:9"),
            embedder=FakeEmbedder(),
            llm=llm,
        )
        # The defaults are calibrated for nomic-embed-text; the fake embedder scores on another scale.
        container.runtime._environment.update(
            min_vector_similarity=0.35, support_threshold=0.45, embedding_model="fake-embedder"
        )
        uvicorn.run(create_app(container), host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")


if __name__ == "__main__":
    main()

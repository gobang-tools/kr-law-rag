"""Embed every pack's sources with the local bge-m3 and bundle the vectors.

Developer-machine step. Requires a loopback Ollama with the embedding model.
Re-run after any change to a pack's sources; the loader refuses a stale index.
--context embeds only packs with a chapters.json into embeddings.context.json (KR_LAW_RAG_INDEX_CONTEXT=1)
and never touches the plain embeddings.json.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kr_law_rag.adapters import OllamaAdapter  # noqa: E402
from kr_law_rag.packs import load_packs  # noqa: E402
from kr_law_rag.semantic import DEFAULT_EMBEDDING_MODEL, Embedder, build_pack_index  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--packs-root", type=Path, default=ROOT / "demo" / "packs")
    parser.add_argument("--model", default=os.getenv("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL))
    parser.add_argument("--only-missing", action="store_true",
                        help="embed only packs without embeddings.json; leave existing indexes untouched")
    parser.add_argument("--context", action="store_true",
                        help="write chapter-aware embeddings.context.json for packs with chapters.json only")
    args = parser.parse_args()
    adapter = OllamaAdapter(os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"), args.model)
    embedder = Embedder(adapter.base_url, args.model, enabled=True)
    built_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    # A stale index would make load_packs refuse the very packs we are about to re-embed.
    if not args.only_missing and not args.context:
        for stale in args.packs_root.glob("*/embeddings.json"):
            stale.unlink()
    for pack_id, pack in load_packs(args.packs_root).items():
        folder = args.packs_root / pack_id
        if args.context:
            if not pack.get("chapters"):
                continue
            index = build_pack_index(folder, pack["sources"], embedder, built_at, chapters=pack["chapters"])
            print(f"{pack_id}: {len(index['items'])} context vectors · dim {index['dim']} · {args.model}")
            continue
        if args.only_missing and (folder / "embeddings.json").is_file():
            continue
        index = build_pack_index(folder, pack["sources"], embedder, built_at)
        print(f"{pack_id}: {len(index['items'])} vectors · dim {index['dim']} · {args.model}")


if __name__ == "__main__":
    main()

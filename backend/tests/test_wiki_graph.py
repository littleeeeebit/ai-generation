"""Committed index counts must be reproducible from tracked repository inputs."""

import json
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize('field', ['decisions', 'pages', 'docs'])
def test_graph_counts_use_only_tracked_sources(field):
    graph = json.loads((ROOT / '.wiki/graph.json').read_text(encoding='utf-8'))
    corpus = json.loads((ROOT / '.wiki/corpus.json').read_text(encoding='utf-8'))
    documents = {doc['path'] for doc in corpus['docs']}
    tracked = set(subprocess.check_output([
        'git', 'ls-files', '-z', '--', ':(top,glob).wiki/decisions/*.md',
        ':(top,glob).wiki/*.md', *sorted(documents),
    ], cwd=ROOT).decode('utf-8').split('\0'))
    sources = {
        'decisions': {p for p in tracked if Path(p).parent.as_posix() == '.wiki/decisions' and p.endswith('.md')},
        'pages': {p for p in tracked if Path(p).parent.as_posix() == '.wiki' and p.endswith('.md')},
        'docs': documents & tracked,
    }
    if field == 'docs':
        assert documents <= tracked, 'the document index must not publish untracked files'
    assert graph['counts'][field] == len(sources[field])

"""Committed index counts must be reproducible from tracked repository inputs."""

import json
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize('index', ['corpus', 'graph'])
def test_committed_indexes_cover_every_tracked_document(index):
    listed = subprocess.check_output([
        'git', 'ls-tree', '-r', '--name-only', '-z', 'HEAD',
    ], cwd=ROOT).decode('utf-8').split('\0')
    excluded = {'node_modules', '.git', 'artifacts', '__pycache__'}
    expected = {path for path in listed if path.endswith('.md') and (path.startswith('docs/') or '/' not in path)
                and not excluded & set(Path(path).parts)}
    data = json.loads(subprocess.check_output(['git', 'show', f'HEAD:.wiki/{index}.json'], cwd=ROOT))
    if index == 'corpus':
        actual = {doc['path'] for doc in data['docs']}
        assert len(actual) == len(data['docs']), 'each document is indexed once'
    else:
        actual = set(data['orphans']) | {edge['b'] for edge in data['edges']} | ({'README.md'} & expected)
    assert actual == expected, 'committed indexes must discover every tracked document'
    if index == 'graph':
        assert data['counts']['docs'] == len(expected)
        assert data['counts']['orphans'] == len(data['orphans'])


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

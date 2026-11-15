import hashlib
import os
from collections import Counter
from pathlib import Path

import pytest

from collector import analysis_web
from collector.combat import identify_teams
from collector.demo import summarize
from collector.replay import read_frames, replay_path, replay_rounds


@pytest.mark.skipif(not os.getenv('ROUNDMIND_TEST_COLOGNE'), reason='set path to Cologne final demos')
@pytest.mark.parametrize(('number', 'map_name'), [(1, 'mirage'), (2, 'anubis'), (3, 'inferno')])
def test_cologne_final_source_tv_rounds(number, map_name, monkeypatch, tmp_path):
    cache = tmp_path / 'analysis'
    cache.mkdir()
    monkeypatch.setattr(analysis_web, 'CACHE', cache)
    demo = Path(os.environ['ROUNDMIND_TEST_COLOGNE']) / f'furia-vs-falcons-m{number}-{map_name}.dem'
    with demo.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    match, cached = analysis_web.analyze(demo, digest)
    assert not cached
    assert match['map'] == f'de_{map_name}' and len(match['players']) == 10
    assert len(match['rounds']) == 21
    _, _, identities = identify_teams(match['rounds'])
    score = Counter(identities[rnd['number']][rnd['winner_side']] for rnd in match['rounds'])
    assert sorted(score.values()) == [8, 13]
    archive = replay_path(cache, digest)
    assert replay_rounds(archive) == list(range(1, 22))
    kill = next(event for event in match['kills'] if event['round'] == 12 and event['enemy'])
    frame = read_frames(archive, {12: {kill['tick']}})[12][kill['tick']]
    assert len(frame) == 10
    kills = sum(row['kills'] for row in summarize(match))
    assert kills == sum(event['enemy'] and bool(event['actor_id']) for event in match['kills'])
    throws = sum(event['action'] == 'throw' for event in match['utility'])
    assert throws and any(event['action'] == 'bomb_planted' for event in match['c4'])
    print(f'{map_name}: {digest} / 21 rounds / {kills} kills / {throws} throws / '
          f'{len(match["c4"])} C4 events / R12 kill {kill["id"]}, sample tick {kill["tick"]}')

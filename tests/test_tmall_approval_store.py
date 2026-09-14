import copy
import json
import multiprocessing
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import pytest

from core import tmall_approval_store as store, tmall_face_swap_submission as guard
from tests.test_tmall_ai_image_chain_script import load_script


def _append_in_process(batch, name, ready):
    ready.wait(timeout=10)
    with store.batch_transaction(batch) as latest:
        latest['results'].append(name)
        store.save_batch(latest, lambda _: '')


def test_transactions_merge_concurrent_process_updates(tmp_path):
    batch = {'batch_id': 'batch', 'json_path': str(tmp_path / 'batch.json'), 'results': []}
    store.save_batch(batch, lambda _: '')
    context = multiprocessing.get_context('spawn')
    ready = context.Barrier(3)
    processes = [context.Process(target=_append_in_process, args=(batch, str(i), ready)) for i in range(3)]
    try:
        for process in processes:
            process.start()
        for process in processes:
            process.join(timeout=15)
            assert process.exitcode == 0
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join()
    assert sorted(store.read_latest(batch)['results']) == ['0', '1', '2']


def test_stale_whole_batch_save_cannot_erase_new_assets(tmp_path):
    batch = {'json_path': str(tmp_path / 'batch.json'), 'assets': ['original']}
    store.save_batch(batch, lambda _: '')
    stale = copy.deepcopy(batch)
    batch['assets'].append('face-result')
    store.save_batch(batch, lambda _: '')
    stale['status'] = 'approved'
    with pytest.raises(ValueError, match='批次已被更新'):
        store.save_batch(stale, lambda _: '')
    assert store.read_latest(batch)['assets'] == ['original', 'face-result']


def test_interrupted_file_publish_preserves_previous_json(tmp_path):
    batch = {'json_path': str(tmp_path / 'batch.json'), 'assets': ['original']}
    store.save_batch(batch, lambda _: '')
    before = Path(batch['json_path']).read_bytes()
    batch['assets'].append('new')
    with patch.object(store.os, 'replace', side_effect=OSError('interrupted before replace')):
        with pytest.raises(OSError):
            store.save_batch(batch, lambda _: '')
    assert Path(batch['json_path']).read_bytes() == before
    assert list(tmp_path.glob('*.tmp')) == []


def test_legacy_batch_without_stored_path_or_revision_can_be_updated(tmp_path):
    path = tmp_path / 'batch.json'
    path.write_text(json.dumps({'batch_id': 'legacy', 'items': []}))
    with store.batch_transaction({'json_path': str(path)}) as latest:
        latest['status'] = 'pending_approval'
        store.save_batch(latest, lambda _: '')
    saved = json.loads(path.read_text())
    assert saved['status'] == 'pending_approval'
    assert saved['revision'] == 1


def test_parallel_face_swaps_and_stale_decisions_preserve_all_results(tmp_path):
    m = load_script()
    source_paths = [tmp_path / f'{name}.png' for name in ('a', 'b')]
    for path in source_paths:
        path.write_bytes(b'original')
    assets = [{'id': path.stem, 'kind': 'ai', 'path': str(path), 'status': 'pending'} for path in source_paths]
    batch = {'batch_id': 'batch', 'json_path': str(tmp_path / 'batch.json'),
             'board_path': str(tmp_path / 'board.html'), 'artifact_dir': str(tmp_path),
             'items': [{'id': 'item', 'style_code': '001', 'assets': assets}]}
    m.save_approval_batch(batch)
    stale_decisions = copy.deepcopy(batch)
    generating = threading.Barrier(3)
    release = threading.Event()

    def prepare(snapshot, asset_id, *_):
        item, source = m.find_approval_asset(snapshot, asset_id)
        return item, source, Path(source['path']), {}, tmp_path / 'model.png', asset_id

    def generate(working, **kwargs):
        assert not working['json_path']  # The temporary generation cannot save a stale batch.
        generating.wait(timeout=5)
        assert release.wait(timeout=5)
        name = kwargs['prompt']
        path = tmp_path / f'result-{name}.png'
        path.write_bytes(b'generated')
        return {'id': f'out-{name}', 'path': str(path), 'kind': 'ai', 'updated_at': 'now'}

    def swap(asset_id):
        snapshot = copy.deepcopy(batch)
        return guard.execute(snapshot, asset_id, 'request-' + asset_id,
                             lambda: m.face_swap_approval_asset(snapshot, asset_id, 'model'))

    with patch.object(m, 'prepare_face_swap_inputs', side_effect=prepare), \
         patch.object(m, 'generate_approval_asset_for_item', side_effect=generate):
        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(swap, name) for name in ('a', 'b')]
            try:
                generating.wait(timeout=5)
                # Provider calls must not lock out human approval changes.
                m.update_approval_decisions(copy.deepcopy(batch), {'a': {'status': 'approved'}})
            finally:
                release.set()
            results = [future.result(timeout=10) for future in futures]
    m.update_approval_decisions(stale_decisions, {'b': {'status': 'rejected'}})
    saved = store.read_latest(batch)
    by_id = {asset['id']: asset for asset in saved['items'][0]['assets']}
    assert set(by_id) == {'a', 'b', 'out-a', 'out-b'}
    assert by_id['a']['status'] == 'approved'
    assert by_id['b']['status'] == 'rejected'
    assert all(path.read_bytes() == b'original' for path in source_paths)
    for result in results:
        replay = guard.execute(batch, result['source_asset_id'], 'request-' + result['source_asset_id'],
                               lambda: pytest.fail('successful request must not generate again'))
        assert replay == result
    assert guard.blocked_assets(batch) == set()

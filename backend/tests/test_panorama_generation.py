from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from studio.engine import qwen21
from studio.pipelines.base import ArtifactRef
from studio.pipelines.panorama_edit import EditRequest, PanoramaEdit


def test_large_cache_is_refused_before_model_validation_without_reducing_baseline(tmp_path, monkeypatch):
    checks = []
    monkeypatch.setattr(qwen21, 'missing', lambda *args: checks.append(args) or [])
    source = ArtifactRef('image', tmp_path / 'synthetic.png', 2880, 1440)
    context = {'artifacts': lambda id: source, 'models_dir': tmp_path, 'tagger_available': lambda: True}
    data = {'source': 1, 'prompt': 'synthetic', 'scene_id': 'scene', 'scene_revision': 1}
    with pytest.raises(ValueError, match='2 megapixels'):
        EditRequest.model_validate({**data, 'cache': True}, context=context)
    assert checks == []
    baseline = EditRequest.model_validate(data, context=context)
    assert (baseline._source.width, baseline._source.height) == (2880, 1440)
    assert len(checks) == 1


@pytest.mark.parametrize('size,mode,shift', [((72, 104), 'capture', 0), ((64, 96), 'seam', 32)])
def test_native_mask_and_alignment_keep_geometry_and_processing_receipt(tmp_path, monkeypatch, size, mode, shift):
    source = Image.new('RGBA', size, (160, 20, 30, 255))
    mask = Image.new('L', size)
    mask.paste(255, (0, 0, size[0] // 2, size[1]))
    refs = {}
    for id, image, kind in [(1, source, 'image'), (2, mask, 'mask')]:
        path = tmp_path / f'{id}.png'
        image.save(path)
        refs[id] = ArtifactRef(kind, path, *size)
    monkeypatch.setattr(qwen21, 'missing', lambda *args: [])
    request = EditRequest.model_validate({'source': 1, 'mask': 2, 'prompt': 'synthetic', 'scene_id': 'scene',
                                         'scene_revision': 1, 'mode': mode, 'seam_shift': shift},
                                         context={'artifacts': refs.get, 'models_dir': tmp_path, 'tagger_available': lambda: True})
    output_size = qwen21.reference_size(*size)
    generated = Image.new('RGBA', output_size, (20, 160, 30, 255))
    model = SimpleNamespace(run=lambda *args: generated)
    context = SimpleNamespace(engine=SimpleNamespace(get=lambda name: model), progress=lambda p: None, check_cancel=lambda: None)
    result, = PanoramaEdit().run(request, context)
    expected = Image.composite(generated, source.resize(output_size, Image.Resampling.LANCZOS),
                               mask.resize(output_size, Image.Resampling.BILINEAR))
    assert np.array_equal(np.asarray(result.image), np.roll(np.asarray(expected), -shift, axis=1))
    assert result.parents == [1, 2]
    assert result.params['input_size'] == list(size)
    assert result.params['reference_size'] == list(output_size)
    assert result.params['reference_resampling'] == ('none' if size == output_size else 'lanczos')
    if mode == 'capture':
        with pytest.raises(ValueError, match='pixel offset'):
            EditRequest.model_validate({**request.model_dump(), 'mode': 'seam'},
                                       context={'artifacts': refs.get, 'models_dir': tmp_path})

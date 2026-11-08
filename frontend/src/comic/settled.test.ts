// npm test: the panel script's settled changes as the script stage shows them
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import type { CraftChange } from './doc.ts'
import { SettledNotices } from './settled.ts'

test('the script stage shows one Korean line per stored change', () => {
  const changes: CraftChange[] = [
    { page: 3, panel: 2, field: 'shot', before: 'close_up', after: 'bust', rule: 'close_ups' },
    { page: 1, panel: 1, field: 'shot', before: 'bust', after: 'wide', rule: 'opens_wide' },
    { page: 1, panel: 1, field: 'emphasis', before: 0.5, after: 0.8000000000000002, rule: 'dominant' },
    { page: 1, panel: 3, field: 'emphasis', before: 0.6, after: 0.3, rule: 'dominant' },
    { page: 1, panel: 2, field: 'continues_from', before: 'a1b2', after: null, rule: 'continuation' },
    { page: 2, panel: 4, field: 'angle', before: 'eye_level', after: 'above', rule: 'shots' },
  ]
  const html = renderToStaticMarkup(createElement(SettledNotices, { changes }))
  const lines = [...html.matchAll(/<li>(.*?)<\/li>/g)].map((m) => m[1].replaceAll('&#x27;', "'"))
  assert.deepEqual(lines, [
    '3쪽 2컷: 구도를 클로즈업에서 가슴 위로 바꿨습니다 (말하는 클로즈업이 연달아 나오지 않도록)',
    '1쪽 1컷: 구도를 가슴 위에서 원경으로 바꿨습니다 (장면의 첫 컷은 장소가 보이도록)',
    '1쪽 1컷: 강조를 0.5에서 0.8로 바꿨습니다 (한 쪽에 두드러지는 컷이 하나 있도록)',
    '1쪽 3컷: 강조를 0.6에서 0.3으로 바꿨습니다 (한 쪽에 두드러지는 컷이 하나 있도록)',
    '1쪽 2컷: 앞 컷에서 이어 그리기를 풀었습니다 (이어 그릴 앞 컷과 구도나 앵글이 달라져서)',
    "2쪽 4컷: 앵글을 '눈높이'에서 '위에서'로 바꿨습니다 (같은 구도와 앵글이 세 컷 연달아 나오지 않도록)",
  ])
  assert.equal(renderToStaticMarkup(createElement(SettledNotices, { changes: [] })), '')
})

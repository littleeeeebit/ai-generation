import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { fileUrl, loraLabel, lorasQuery, patchLora, pickable, type Lora, type LoraPatch } from './api'
import { Icon } from './ui/icons'
import './ui/loras.css'

/** The family badge a card shows above its rank: the model the file was trained for. */
const familyText = (l: Lora) =>
  l.family === 'wan' ? `Wan${l.expert ? ` · ${l.expert === 'high' ? '높은 노이즈' : '낮은 노이즈'}` : ''}`
    : l.family === 'h3' ? 'H3'
      : l.blocks === 40 ? '2.9B' : '기본 → 변환'

/** Every file under loras_dir: usable Anima, Wan and H3 LoRAs as cards, the rest dimmed with the
 *  reason. `refuse` says why "쓰기" cannot add a file to the bar in its current mode; it shows next to the button. */
export function Loras({ onUse, refuse }: { onUse: (lora: Lora) => void; refuse: (lora: Lora) => string | null }) {
  const { data: loras = [], isSuccess } = useQuery(lorasQuery)
  const qc = useQueryClient()
  const [favorites, setFavorites] = useState(false)
  const [selected, setSelected] = useState<Lora | null>(null)
  const [zoom, setZoom] = useState<Lora | null>(null)
  const [copied, setCopied] = useState('')
  const inspector = useRef<HTMLDialogElement>(null)
  const lightbox = useRef<HTMLDialogElement>(null)
  const patch = async (name: string, body: LoraPatch) => {
    await patchLora(name, body)
    await qc.invalidateQueries({ queryKey: lorasQuery.queryKey })
  }
  const usable = pickable(loras)
  const other = loras.filter((l) => !l.selectable)
  const shown = favorites ? usable.filter((l) => l.favourite) : usable
  const favouriteCount = usable.filter((l) => l.favourite).length

  const open = (l: Lora) => {
    setSelected(l)
    inspector.current?.showModal()
  }
  const use = (l: Lora) => {
    onUse(l)
    setCopied(`${loraLabel(l.name)} 쓰기`)
  }

  return (
    <>
      <section className="library scroll" aria-labelledby="library-title">
        <div className="library-head">
          <h1 id="library-title"><span className="prefix">LoRA </span>라이브러리</h1>
          <div className="filters" role="group" aria-label="LoRA 필터">
            <button type="button" data-filter="all" aria-pressed={!favorites} onClick={() => setFavorites(false)}>
              전체 <span className="count">{usable.length}</span>
            </button>
            <button type="button" data-filter="favorites" aria-pressed={favorites} onClick={() => setFavorites(true)}>
              <Icon name="star" className="icon" />즐겨찾기 <span className="count" id="favorite-count">{favouriteCount}</span>
            </button>
          </div>
        </div>
        {isSuccess && loras.length === 0 && <p className="empty">LoRA 없음 · models/loras</p>}
        <ul className="entries" id="entries">
          {shown.map((l) => {
            const label = loraLabel(l.name)
            const refused = refuse(l)
            const isSelected = selected?.name === l.name
            return (
              <li className="entry" key={l.name} data-selected={isSelected}>
                <button
                  className="preview"
                  type="button"
                  aria-label={`${label} 상세 보기`}
                  aria-expanded={isSelected}
                  aria-controls="inspector"
                  onClick={() => open(l)}
                >
                  {l.preview_id != null
                    ? <img className="art" src={fileUrl(l.preview_id)} alt={`${label} 미리보기`} loading="lazy" />
                    : <span className="art placeholder">미리보기 없음</span>}
                  <span className="expand"><Icon name="expand" className="icon" /></span>
                </button>
                <div className="entry-info">
                  <h2>
                    <button className="entry-name" type="button" aria-controls="inspector" aria-expanded={isSelected} onClick={() => open(l)}>
                      {label}<Icon name="chevron" className="icon phone-only" />
                    </button>
                  </h2>
                  <div className="actions">
                    <button
                      className="favorite icon-button"
                      type="button"
                      aria-label={`${label} 즐겨찾기`}
                      aria-pressed={l.favourite}
                      title={l.favourite ? '즐겨찾기 해제' : '즐겨찾기 추가'}
                      onClick={() => void patch(l.name, { favourite: !l.favourite })}
                    >
                      <Icon name="star" className="icon" />
                    </button>
                    <button className="use" type="button" disabled={refused !== null} title={refused ?? undefined} onClick={() => use(l)}>
                      <Icon name="check" className="icon used-icon" />쓰기
                    </button>
                  </div>
                  <div className="technical">
                    <span>{familyText(l)}</span><span className="sep">·</span>
                    <span title="랭크">r{l.rank ?? '?'}</span><span className="sep">·</span>
                    <span title="알파">α{l.alpha ?? '?'}</span>
                    {l.has_te && <span title="텍스트 인코더도 학습함">TE</span>}
                    {refused && <span className="refusal">{refused}</span>}
                    <button
                      className="detail-link"
                      type="button"
                      aria-expanded={isSelected}
                      aria-controls="inspector"
                      title={`${label} 트리거 단어 편집`}
                      onClick={() => open(l)}
                    >
                      <span className="detail-copy">상세</span><span className="trigger-copy">트리거 단어</span>
                      <Icon name="chevron" className="icon" />
                    </button>
                  </div>
                </div>
              </li>
            )
          })}
        </ul>
        {favorites && shown.length === 0 && usable.length > 0 && <p className="empty" id="empty">즐겨찾기 없음</p>}
        {other.length > 0 && (
          <details className="unusable">
            <summary><Icon name="chevron" className="chev" /><span>쓸 수 없는 파일 {other.length}개</span></summary>
            <ul>
              {other.map((l) => (
                <li key={l.name}><span>{l.name}</span><span className="muted">{l.reason}</span></li>
              ))}
            </ul>
          </details>
        )}
      </section>
      <dialog id="inspector" aria-labelledby="detail-title" ref={inspector} onClose={() => setSelected(null)}>
        {selected && <Inspector lora={selected} refuse={refuse(selected)} onPatch={(b) => void patch(selected.name, b)} onUse={() => use(selected)} onZoom={() => { lightbox.current?.showModal(); setZoom(selected) }} />}
      </dialog>
      <dialog id="lightbox" aria-label="확대 미리보기" ref={lightbox}>
        {zoom?.preview_id != null && (
          <>
            <img className="art" src={fileUrl(zoom.preview_id)} alt={`${loraLabel(zoom.name)} 미리보기`} />
            <button className="icon-button" type="button" aria-label="미리보기 닫기" onClick={() => lightbox.current?.close()}>
              <Icon name="close" className="icon" />
            </button>
          </>
        )}
      </dialog>
      <div id="status" role="status" aria-live="polite">{copied && <><Icon name="check" className="icon" />{copied}</>}</div>
    </>
  )
}

function Inspector({ lora: l, refuse: refused, onPatch, onUse, onZoom }: {
  lora: Lora
  refuse: string | null
  onPatch: (b: LoraPatch) => void
  onUse: () => void
  onZoom: () => void
}) {
  const label = loraLabel(l.name)
  return (
    <>
      <div className="dialog-head">
        <h2 id="detail-title">{label}</h2>
        <button className="icon-button" type="button" aria-label="상세 닫기" onClick={(e) => e.currentTarget.closest('dialog')?.close()}>
          <Icon name="close" className="icon" />
        </button>
      </div>
      <div className="inspector-body scroll">
        <button className="large-preview" type="button" aria-label="미리보기 확대" onClick={onZoom}>
          {l.preview_id != null
            ? <img className="art" src={fileUrl(l.preview_id)} alt={`${label} 미리보기`} />
            : <span className="art placeholder">미리보기 없음</span>}
          <span className="expand"><Icon name="expand" className="icon" /></span>
        </button>
        <div className="field">
          <label htmlFor="trigger" className="trigger-label">트리거 단어 <small>(쉼표로 구분)</small></label>
          <TriggerWords id="trigger" value={l.trigger_words} onSave={(trigger_words) => onPatch({ trigger_words })} />
        </div>
        <section className="tag-data">
          <h3>태그</h3>
          <p id="tags">{l.top_tags.join(', ') || '없음'}</p>
        </section>
        <section className="metadata">
          <h3>세부 정보</h3>
          <dl>
            <dt>모델</dt><dd>{familyText(l)}</dd>
            <dt>랭크</dt><dd id="rank">{l.rank ?? '?'}</dd>
            <dt>알파</dt><dd id="alpha">{l.alpha ?? '?'}</dd>
            <dt>텍스트 인코더 학습</dt><dd id="te" data-enabled={l.has_te}>{l.has_te ? '예' : '아니요'}</dd>
          </dl>
        </section>
      </div>
      <div className="inspector-footer">
        <button
          className="favorite icon-button"
          id="detail-favorite"
          type="button"
          aria-label="즐겨찾기"
          aria-pressed={l.favourite}
          onClick={() => onPatch({ favourite: !l.favourite })}
        >
          <Icon name="star" className="icon" />
        </button>
        <button className="primary" id="detail-use" type="button" disabled={refused !== null} title={refused ?? undefined} onClick={onUse}>쓰기</button>
      </div>
    </>
  )
}

function TriggerWords({ id, value, onSave }: { id?: string; value: string[]; onSave: (v: string[]) => void }) {
  const joined = value.join(', ')
  const [text, setText] = useState<string | null>(null) // null: not being edited
  const save = () => {
    if (text === null) return
    const words = text.split(',').map((w) => w.trim()).filter(Boolean)
    setText(null)
    if (words.join(', ') !== joined) onSave(words)
  }
  return (
    <input
      id={id}
      type="text"
      aria-label="트리거 단어 (쉼표로 구분)"
      placeholder="트리거 단어"
      autoComplete="off"
      spellCheck={false}
      value={text ?? joined}
      onChange={(e) => setText(e.target.value)}
      onBlur={save}
      onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }}
    />
  )
}

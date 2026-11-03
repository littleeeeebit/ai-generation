"""Historical whole-page cuts retain their SFX and geometry contracts after hybrid adoption."""

from test_comic_pagelayout import episode as pagelayout_episode

from studio.comic import service
from studio.comic.models import EpisodeSettings, Page, Panel, Sfx, rect

def test_a_sound_is_dropped_only_over_an_image_a_page_render_cut_whatever_the_latest_run():
    p = Panel(order=0, polygon=rect(0, 0, 1, 1), prompt="rain", image_id=10)
    page = Page(index=0, side="left", panels=[p], sfx=[Sfx(text="쏴아", x=0.5, y=0.5)])
    pid = str(p.id)

    def st(latest: dict, page_outputs: list[int]) -> dict:
        page_run = {"stage": "page", "status": "done" if page_outputs else "failed", "outputs": page_outputs}
        return {"runs": {"page": page_run, "latest": {"stage": "render", **latest}}, "panels": {pid: {"run_id": "latest"}}}

    # A page render that failed over an Anima image: the image never drew the sound, so it stays vector.
    assert service.showing(page, {}, st({"snapshot": {"renderer": "moss_page"}}, [])).sfx
    # A page cut still shown after a later Anima render failed: the cut drew the sound, so it is not lettered again.
    page.panels[0].image_id = 20
    assert service.showing(page, {}, st({"snapshot": {}}, [20])).sfx == []


def test_a_frame_reshaped_within_its_box_stales_the_page_render():
    page, sc, _ = pagelayout_episode()
    page.sfx = []
    es = EpisodeSettings(renderer="moss_page")
    before, prompt = service.page_input_hash(page, sc, es, [page]), service.page_layout(page, sc, es, [page]).prompt
    page.panels[2].polygon = [(0.03, 0.5), (0.97, 0.5), (0.90, 0.97), (0.03, 0.97)]  # a trapezoid, the same box
    assert service.page_layout(page, sc, es, [page]).prompt == prompt  # the layout holds boxes only
    assert service.page_input_hash(page, sc, es, [page]) != before  # the scaffold draws the polygon

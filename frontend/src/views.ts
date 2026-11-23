/** The header's two navigation lists. The 개발자 switch shows one or the other; these constants are
 * the whole mechanism that keeps the measurement screens out of normal work. */
export const NORMAL_VIEWS = ['Gallery', 'Freefield', 'Panorama', 'Comics', 'Characters', 'LoRAs', 'Models', 'Settings'] as const
export const DEVELOPER_VIEWS = ['PoseBenchmark', 'LayoutChooser'] as const

export type NormalView = (typeof NORMAL_VIEWS)[number]
export type DeveloperView = (typeof DEVELOPER_VIEWS)[number]

export const VIEW_LABEL: Record<NormalView | DeveloperView, string> = {
  Gallery: '갤러리', Freefield: 'Freefield', Panorama: '파노라마', Comics: '만화', Characters: '캐릭터', LoRAs: 'LoRA', Models: '모델', Settings: '설정',
  PoseBenchmark: '포즈 벤치마크', LayoutChooser: '레이아웃 비교',
}

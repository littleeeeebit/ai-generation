---
scope: project
severity: preference
triggers: []
domain: ''
title: "Anima 그림의 샘플링 단계가 40~46% 빨라지고 그래픽 메모리를 2GB 덜 쓴다"
pr: 56
merged: 2026-10-30
branch: "speed-anima-int8-runtime-lora"
---

# Anima 그림의 샘플링 단계가 40~46% 빨라지고 그래픽 메모리를 2GB 덜 쓴다

What. 변환해 둔 Anima 모델에서 행렬 곱셈 층의 가중치를 8비트 정수로 줄인 모델 파일(약 3GB)을 한 번 만들어 두는 도구를 추가했다. 줄이기 전에 값을 회전시켜 고르게 펴는 방식을 써서 오차를 줄였다. 텍스트 쪽 입력을 받는 작은 층 두 종류는 정수로 바꾸면 오히려 느려서 그대로 두었다. - 위치: `tools/quantize_anima.py`의 `quantize`, `quant.py`의 `quantize_weight`, `registry. …

Why. 스튜디오의 이미지 창과 만화 패널 그리기는 Anima라는 그림 모델이 노이즈를 여러 단계에 걸쳐 다듬어 그림을 만든다. 모델의 계산 대부분은 큰 행렬 곱셈이고, 그동안은 이를 16비트 실수로 했다. 그림 한 장의 시간 대부분이 행렬 곱셈이었고, 이 그래픽카드는 정수 곱셈을 16비트 실수 곱셈보다 몇 배 빠르게 한다.

Source. PR #56 · `speed-anima-int8-runtime-lora`

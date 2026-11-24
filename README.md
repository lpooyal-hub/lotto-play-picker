# Lotto Play Picker

로또 6/45 당첨 이력을 수집·분석해 다음 회차용 추천 조합을 만들고, 실제 추첨 결과와 비교해 기록하는 개인 데이터 파이프라인입니다.

> 로또는 각 조합의 당첨 확률이 같은 독립 무작위 추첨입니다. 이 프로젝트의 통계 모델은 당첨을 예측하거나 확률을 높인다고 주장하지 않으며, 과거 분포를 참고해 균형 잡힌 조합을 구성하는 취미용 도구입니다.

## 동작 방식

1. 동행복권 데이터로 `lotto_draws`를 최신 상태로 동기화합니다.
2. 아직 확인하지 않은 추천 기록을 실제 당첨 번호와 비교합니다.
3. 다음 회차 추천 5조합을 생성해 `lotto_predictions`에 저장합니다.
4. 화면은 저장된 최신 추천과 과거 적중 결과를 조회합니다.

같은 회차의 추천이 이미 있으면 기존 추천을 반환합니다. Docker 백엔드는 매일 최신 상태를 점검하고, Vercel Cron은 토요일 추첨 이후 동기화·결과 확인·다음 회차 생성을 예약합니다. 1회부터 예정된 최신 발표 회차까지 유효한 데이터가 연속되어야 추천을 생성합니다. 공급처 지연이나 누락이 있으면 다음 동기화에서 다시 시도합니다.

## 추천 모델 v3.0

기본 방식은 **균등 무작위**입니다. 1~45 전체에서 비복원으로 6개를 뽑고, 한 요청 안에서 같은 조합이 다시 나오면 다시 뽑습니다. 과거에 당첨된 조합도 후보에 포함됩니다. `uniform-disjoint` 옵션은 균등 셔플을 나눠 5장에 30개의 서로 다른 번호를 사용합니다. 이 옵션은 번호 겹침을 줄이며, 조합당 당첨 확률은 기본 방식과 같습니다.

두 런타임에서 동일한 32비트 시드와 전략을 쓰면 동일한 결과가 나옵니다. 주간 추천 시드는 버전·전략·대상 회차에서 결정하고, 즉석 추천은 시드를 지정하지 않으면 매번 새 시드를 생성합니다. 당첨 이력은 균등 선택에 영향을 주지 않으며, 생성 조건에 회차 범위와 주 번호 데이터의 SHA-256을 기록합니다.

최종 평가 1000~1228회에서 조합당 평균 적중은 균등 무작위 **0.7965**, v2.1 **0.8009**, 중복 없는 무작위 **0.7904**, 통계 후보 **0.7895**였습니다. v2.1의 균등 무작위 대비 차이는 **+0.0044개**(95% 구간 **−0.0585~+0.0673**)였습니다. 통계 후보는 사전 채택 기준에 미달했습니다. 모델 비교, 제거 실험 9개, 당첨금 처리와 재현 절차는 [v3.0 검증 보고서](docs/lotto-v3-validation.md)와 [실행 결과 JSON](docs/lotto-v3-backtest.json)에 있습니다.

## 기존 추천 모델 v2.1과 Brier 분석

추천 모델은 결정론적으로 동작하므로 같은 당첨 이력에서는 같은 결과를 반환합니다.

번호별 빈도는 기본적으로 전체 이력에 같은 비중을 줍니다. 최근 빈도는 104회차 반감기로 계산합니다. 최근 208개 회차를 104개씩 두 구간으로 나누고, 각 회차보다 앞선 데이터로만 번호별 출현율을 계산합니다. 두 구간 모두에서 전체 빈도와 균등 기준(`6/45`)보다 브라이어 점수(평균 제곱 오차)가 낮을 때만 최근 빈도를 25% 섞습니다. 검증 구간 시작 전 이력이 100회 이상 쌓여야 이 비교를 수행합니다.

로컬 1~1228회 자료에서 각 회차 직전 이력으로 101~1228회를 평가한 결과, 평균 브라이어 점수는 균등 기준 `0.115556`, 전체 빈도 `0.115798`, 최근 빈도 25% 혼합 `0.115799`였습니다. 1229회 추천에 적용하는 직전 두 구간도 활성화 기준을 충족하지 못했습니다. 이 비교는 개별 번호의 출현율을 평가합니다.

조합을 만들 때는 전체 이력의 번호 쌍, 합계, 홀짝, 저고, 번호 폭, 연속수, 끝수 분포를 참고하고 추천 5조합의 겹침을 줄입니다. 주간 추천에는 대상 회차 이전 이력만 사용합니다.

v2.1 구현은 비교 기준으로 유지합니다. 운영 v3.0은 `lib/lottoV3.js`와 `backend/app/lotto_v3.py`를 사용하고, 공통 테스트 벡터로 시드·조합·당첨 판정의 일치를 검증합니다.

- Next.js: `lib/lottoModel.js`
- FastAPI: `backend/app/lotto_model.py`
- 결과 비교와 공개 인터페이스: `lib/picker.js`, `backend/app/picker.py`

## 기술 구성

- Next.js App Router / Vercel Functions
- FastAPI / APScheduler
- Supabase Postgres
- Playwright 기반 동행복권 조회 fallback

## Supabase 테이블

Supabase SQL Editor에서 실행합니다.

```sql
create table if not exists lotto_draws (
  draw_no integer primary key,
  numbers integer[] not null,
  bonus_number integer not null,
  draw_date date,
  synced_at timestamptz not null default now()
);

alter table lotto_draws enable row level security;

create policy "public can read lotto draws"
on lotto_draws
for select
to anon
using (true);

grant select on table lotto_draws to anon;
grant select, insert, update, delete on table lotto_draws to service_role;

create table if not exists lotto_predictions (
  id uuid primary key default gen_random_uuid(),
  target_draw_no integer not null unique,
  picks jsonb not null,
  generated_at timestamptz not null default now(),
  model_version text,
  generation_metadata jsonb,
  winning_numbers integer[],
  bonus_number integer,
  match_results jsonb,
  checked_at timestamptz
);

alter table lotto_predictions enable row level security;

create policy "public can read lotto predictions"
on lotto_predictions
for select
to anon
using (true);

grant select on table lotto_predictions to anon;
grant select, insert, update, delete on table lotto_predictions to service_role;
```

기존 DB는 배포 전에 [추가 컬럼 마이그레이션](supabase/migrations/001_prediction_generation_metadata.sql)을 적용합니다. 기존 행의 새 컬럼은 `null`이며 기존 추천과 확인 결과는 변경하지 않습니다. 구형 스키마에 두 컬럼이 없다는 PostgREST 오류가 확인되면 기존 형식으로 저장하고 경고를 남깁니다. 운영 DB에 회차별 고유 제약(`target_draw_no UNIQUE`)이 있는지도 확인합니다.

## 환경변수

`.env.example`을 참고해 `.env.local`을 구성합니다.

```bash
NEXT_PUBLIC_SUPABASE_URL=
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=
SUPABASE_SECRET_KEY=
CRON_SECRET=
LOTTO_BACKEND_URL=
NEXT_PUBLIC_API_BASE_URL=

ENABLE_LOTTO_SCHEDULER=true
LOTTO_SCHEDULER_CRON=0 0 * * *
WEEKLY_SCHEDULER_TIMEZONE=Asia/Seoul
```

- Next.js와 FastAPI의 HTTP 유지보수에는 `CRON_SECRET`과 일치하는 Bearer 인증이 필요합니다. 운영 배포 환경에 비밀값을 먼저 설정합니다. 설정이 비어 있으면 `503`, 인증이 잘못되면 `401`을 반환합니다. 내부 APScheduler는 앱 내부 함수를 호출합니다.
- Next.js의 서버 전용 `LOTTO_BACKEND_URL`에는 동일한 DB를 사용하는 신뢰된 FastAPI의 HTTPS 원본을 설정합니다. 두 서비스에 같은 `CRON_SECRET`을 설정하면 Next.js는 공식 번호 조회 실패 시 FastAPI를 사용하고, 결과 확인에 필요한 공식 변동 당첨금도 가져올 수 있습니다. 두 응답의 번호·보너스가 일치해야 적용하며, 확인되지 않은 1~3등 금액은 정산을 보류합니다.
- `SUPABASE_SECRET_KEY`는 서버에서만 사용하고 브라우저에 노출하지 않습니다.
- `NEXT_PUBLIC_API_BASE_URL`은 프론트엔드와 FastAPI를 별도 배포할 때만 설정합니다.
- 기존 `ENABLE_WEEKLY_SCHEDULER`, `WEEKLY_SCHEDULER_CRON`도 하위 호환용으로 인식합니다.

## 로컬 실행

```bash
npm install
npm run dev
```

로또 XLSX 초기 데이터를 Supabase에 넣을 때는 루트의 `lotto.xlsx`와 `.env.local`을 준비한 뒤 실행합니다.

```bash
python3 scripts/import_lotto_xlsx.py
```

## Docker 백엔드

```bash
docker compose up -d --build
```

기본 포트는 호스트 `8020`에서 컨테이너 `8000`으로 연결됩니다. 운영 환경에서는 reverse proxy 또는 gateway를 통해 HTTPS로 노출하는 구성을 권장합니다.

Docker 스케줄러는 기본적으로 매일 `00:00 (Asia/Seoul)`에 최신 상태를 확인합니다. 이미 회차 데이터와 다음 추천이 준비되어 있으면 아무 작업도 하지 않습니다.

## 수동 유지보수

```bash
curl -H "Authorization: Bearer $CRON_SECRET" "https://lotto-play-picker.vercel.app/api/cron/sync-draws"
curl -H "Authorization: Bearer $CRON_SECRET" "https://lotto-play-picker.vercel.app/api/cron/check-result"
curl -H "Authorization: Bearer $CRON_SECRET" "https://lotto-play-picker.vercel.app/api/cron/generate-weekly"
curl -X POST -H "Authorization: Bearer $CRON_SECRET" "$LOTTO_BACKEND_URL/api/run-weekly-maintenance"
```

## API

Next.js / Vercel Functions:

- `POST /api/generate`: 저장된 이력을 확인하고 즉석 추천을 생성합니다. `count`(1~20), `seed`(0~4294967295), `strategy`(`uniform` 또는 `uniform-disjoint`)는 선택입니다. 기존 `picks`, `modelVersion`, `history`와 함께 `generation`을 반환합니다.
- `GET /api/predictions`: 저장된 추천 기록 조회
- `GET /api/cron/sync-draws`: 누락된 회차 데이터 동기화
- `GET /api/cron/check-result`: 미확인 추천의 실제 결과 기록
- `GET /api/cron/generate-weekly`: 다음 회차 추천 생성

FastAPI backend:

- `GET /health`: 상태 확인
- `GET /api/predictions`: 저장된 추천 기록 조회
- `POST /api/sync-draws`: 누락 회차 동기화
- `POST /api/check-result`: 미확인 추천의 실제 결과 기록
- `POST /api/generate-weekly`: 다음 회차 추천 생성
- `POST /api/run-weekly-maintenance`: 동기화 → 결과 확인 → 다음 회차 추천 일괄 실행
- `GET /api/draws/{draw_no}`: Bearer 인증을 받아 해당 회차를 반환합니다. `with_prizes=true`면 공식 당첨금도 조회합니다.

## Vercel Cron

`vercel.json` 기준으로 토요일 추첨 이후 다음 순서로 실행합니다. 시간은 UTC입니다.

- `12:00`: 회차 동기화
- `12:05`: 기존 추천 결과 확인
- `12:10`: 다음 회차 추천 생성

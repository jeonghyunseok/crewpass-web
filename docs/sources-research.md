# 소스 조사 원문 기록 (2026-12-12)

MCP·브라우저·curl로 직접 확인한 값만 적었다. 재확인할 때 같은 명령을 쓰면 된다.

## 1. 구 건설일드림넷 도메인

```
$ getent hosts cid.cw.or.kr          → (응답 없음)
$ curl https://cid.cw.or.kr/         → Could not resolve host
$ getent hosts www.cid.or.kr         → 110.45.239.186
$ curl http://www.cid.or.kr/job/openApi/service/getJobOpenInfoList.do?...  → 연결 실패
$ nc -z 110.45.239.186 80 / 443      → closed/filtered
```
→ 2025년 1월 건설e음(`eum.cw.or.kr`)으로 통합. 공공데이터포털 15012192 문서의 요청주소가 이 폐쇄 도메인이라 **문서상 API는 실제로 호출 불가**.

## 2. 건설e음 (eum.cw.or.kr)

```
$ curl https://eum.cw.or.kr/robots.txt   → HTTP 404 (파일 없음 = 제한 없음)
$ curl https://eum.cw.or.kr/main         → 200 (JS 리다이렉트 /main)
$ curl https://eum.cw.or.kr/web/job/WEBJOB100M00 → 200 "지역별 : 일자리정보"
```

화면이 쓰는 공개 JSON (로그인 불필요, 세션 쿠키 + Referer 필요):

```
POST https://eum.cw.or.kr/api/selectLhldyInfoUntySrch
{
  "workAreaList": "경기 하남시",
  "orderBy": "FRST_REG_YMD",
  "searchWord": "경기 하남시",
  "searchObj": {},
  "periodFrom": "20261112", "periodTo": "20261212",
  "dateFlag": "1month", "pageNo": 1, "recordCount": 50, "isCondition": "N"
}
→ _data_.totalRecordCount, _data_.csUxJoJbhntJobInfoUntyInqOutBVOList[]
```

쿠키 없이 호출하면 **403**(WAF). 페이지를 먼저 GET해 `JSESSIONID`를 받고 Referer를 붙이면 200. 이는 브라우저와 동일한 공개 접근이다.

응답 필드(실측):

```
joCertNo, coNm, rcrutTtl, wagesAmtSeCd/Nm(2=일급, 3=월급), wagesAmtCn,
workArea, workArea1/2, crrNm, rcrutCtrtSeCd/Nm(C=상용직, D=일용직),
rcptDdlnYmd(마감), frstRegYmd(등록), rcrutInfoUrlAddr(원문 링크)
```

지역별 실측(최근 1개월):

| 지역 | 건수 |
|---|---|
| 경기 하남시 | 13 (전부 상용직) |
| 경기 성남시 | 38 |
| 경기 광주시 | 27 |
| 경기 남양주시 | 54 |
| 서울 송파구 | 32 |
| 서울 강동구 | 7 |
| 합계(중복 제거) | **167**, 그중 일용직 **13** |

일용직 예시(실제 값):

- 분당 현장 철근공 모집 · 경기 성남시 분당구 · 180,000~200,000원
- 옥상방수 에폭시/우레탄 · 경기 남양주시 · 160,000~180,000원
- [방이동] 공동주택 신축 신호수 · 서울 송파구 · 130,000원
- 경기광주 민간공원 특례사업 2B/L · 120,000원
- 아스콘포장 장비·현장 보조 · 10,320원(시급 표기로 판단)

## 3. 고용24 오픈API

```
$ curl https://www.work24.go.kr/robots.txt
Allow: /
disallow: /cm/common/ /sa/ /ei/ /cm/f/c/0100/selectUnifySearchPost.do

$ curl ".../callOpenApiSvcInfo210L01.do?callTp=L&returnType=XML"       → <error>authKey는 필수 입니다.</error>
$ curl "...&authKey=TESTKEY"                                           → <error>신청하신 OpenApi 서비스가 존재하지 않습니다</error>
```
→ **기업회원 인증키 필수**. 공공데이터포털 고지: `공공저작물 : 출처표시, 상업적 이용금지, 변경금지 (제4유형)`.
→ 상업 서비스에 그대로 쓸 수 없다. 어댑터(`collector.Work24Source`)만 두고 키가 있을 때 동작.

## 4. 공공데이터포털

| 데이터셋 | 이용허락 | 실제 호출 |
|---|---|---|
| 한국고용정보원_워크넷 채용정보(3038225) | 제4유형(상업적 이용금지) | 키 필요 |
| 건설근로자공제회_건설근로자 취업정보(15012192) | **제한 없음** | 요청주소가 `http://www.cid.or.kr/...` (폐쇄) → 불가 |

## 5. 민간 구인 사이트 robots

- 잡코리아: GPTBot·ClaudeBot·Google-Extended 등 AI 크롤러 전면 차단
- 사람인: GPTBot `Disallow: /`
- 알바천국: `Disallow: /` 후 일부 경로만 Allow
→ **사용하지 않는다.** (MVP에 코드 없음)

## 6. 기준값

- 2026년 최저임금: 시간급 **10,320원**, 월 2,156,880원(209시간) — 고용노동부 고시 제2025-47호(2025-08-05)
- 2026년 상반기 시중노임단가(1일 8시간) — 대한건설협회 임금실태조사
  보통인부 172,068 / 형틀목공 275,790 / 철근공 268,187 / 콘크리트공 273,540 / 방수공 228,286 / 타일공 290,939 / 미장공 277,276 / 조적공 270,807 / 도장공 263,017 / 배관공 247,897 / 내선전공 273,676 / 용접공 282,536 / 비계공 281,939 / 특별인부 226,122 / 작업반장 215,907
  (전체 118직종은 `data/wage_rows.json`)


## 7. 좌표 데이터 (2026-12-12 추가)

- 시·군·구 250곳: 통계청 SGIS 기초자치단체 중심점(2017) — `cubensys/Korea_District` CSV(EUC-KR, WGS84)
- 시 단위 154곳: 소속 구·시 중심점 평균
- 역 50곳: OpenStreetMap Nominatim (© OpenStreetMap contributors, ODbL 1.0), 1.1~2초 간격 1회 수집 후 `data/stations_cache.json` 캐시
  - 한글 검색이 비는 역은 영문명으로 재시도, 잘못 잡힌 1건(대구역)은 수동 좌표로 교체
- 공고 좌표는 시·군·구 중심점이다. 같은 시·군·구 공고는 거리 대신 "같은 ○○시"로 표시해 오차를 숨기지 않는다.

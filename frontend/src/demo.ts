// 화면 배치 확인용 예시. 운영 정책, 원본 필드 또는 API 응답 계약과 독립적이다.
export const recent = [
  ['09:42:18', '메일', '외부 수신자 대량 메일 발송', 3, '대기'],
  ['09:35:06', '문서 보안', '비인가 문서 반출 시도', 1, '진행 중'],
  ['09:21:47', '웹 프록시', '비인가 클라우드 업로드', 2, '대기'],
  ['09:08:31', 'VPN', '비정상 시간대 원격 접속', 1, '완료'],
  ['08:54:22', '메일', '민감 정보 포함 첨부파일 발송', 4, '진행 중'],
  ['08:40:09', '문서 보안', '대량 문서 다운로드', 2, '완료'],
  ['08:35:41', '웹 프록시', '미승인 파일 공유 서비스 이용', 1, '완료'],
  ['08:28:12', 'VPN', '해외 접속 감지', 1, '대기'],
] as const

export function dayLabel(daysAgo: number, full = false) {
  const date = new Date()
  date.setDate(date.getDate() - daysAgo)
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return full ? `${date.getFullYear()}-${month}-${day}` : `${month}/${day}`
}

export const samples = {
  total: [13, 23, 18, 28, 15, 22, 19, 12, 24, 18, 32, 21, 27, 14],
  waiting: [2, 5, 2, 4, 2, 6, 3, 2, 4, 1, 5, 2, 3, 4],
  active: [5, 8, 6, 9, 3, 6, 7, 4, 7, 6, 9, 6, 8, 3],
}
export const services = [
  { name: '메일', color: '#4169ef', share: 0.4 },
  { name: '문서 보안', color: '#8064e8', share: 0.28 },
  { name: '웹 프록시', color: '#18b5ac', share: 0.2 },
  { name: 'VPN', color: '#f5ab44', share: 0.12 },
]

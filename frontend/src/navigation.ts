import {
  Stethoscope, Database, ShieldOff, Activity, Blocks, ClipboardCheck, FileClock, FileSpreadsheet, FileText, History,
  LayoutDashboard, ListFilter, Mail, Network, Plug, Send, ShieldCheck, Users,
  type LucideIcon,
} from 'lucide-react'

export type MenuItem = {
  label: string
  path: string
  icon: LucideIcon
  description: string
  columns?: string[]
}

export const groups: { title: string; items: MenuItem[] }[] = [
  { title: '업무 관리', items: [
    { label: '대시보드', path: '/', icon: LayoutDashboard, description: '탐지 및 소명 처리 현황' },
    { label: '탐지 현황', path: '/detections', icon: Activity, description: '서비스별 탐지 내역과 소명 처리 상태를 확인합니다.' },
    { label: '소명 처리', path: '/responses', icon: ClipboardCheck, description: '소명 상태와 개별 검토 의견을 관리합니다.' },
    { label: '소명 이력', path: '/history', icon: History, description: '상태 변경과 담당자 검토 이력을 확인합니다.' },
  ] },
  { title: '정책 관리', items: [
    { label: '업무 시스템 관리', path: '/services', icon: Blocks, description: '탐지 정책을 적용할 서비스를 관리합니다.', columns: ['서비스명', '연결 정책', '사용 상태'] },
    { label: '로그소스 관리', path: '/sources', icon: Database, description: '시스템과 행위 유형 연결' },
    { label: '탐지 예외 관리', path: '/exceptions', icon: ShieldOff, description: '자동 처리 제외 조건' },
    { label: '탐지 정책 관리', path: '/policies', icon: ShieldCheck, description: '서비스별 탐지 정책과 적용 상태를 관리합니다.', columns: ['탐지 정책', '서비스', '연결 룰', '사용 상태'] },
    { label: 'QRadar 룰 매핑', path: '/rules', icon: Network, description: 'QRadar 룰과 정책의 연결 상태를 확인합니다.', columns: ['QRadar 룰', '서비스', '탐지 정책', '매핑 상태'] },
    { label: '로그 추출 설정', path: '/extraction', icon: ListFilter, description: '정책별 AQL과 필드 매핑, 집계 조건을 관리합니다.', columns: ['탐지 정책', 'AQL', '필드 매핑', '집계 조건'] },
  ] },
  { title: '템플릿 관리', items: [
    { label: '메일 템플릿', path: '/templates/mail', icon: Mail, description: '소명 요청 메일의 제목과 본문 양식을 관리합니다.' },
    { label: '요약 템플릿', path: '/templates/summary', icon: FileText, description: '메일에 포함할 요약표 양식을 관리합니다.' },
    { label: 'Excel 템플릿', path: '/templates/excel', icon: FileSpreadsheet, description: '대상자별 상세자료의 Excel 양식을 관리합니다.' },
  ] },
  { title: '시스템 관리', items: [
    { label: '임직원 명단', path: '/employees', icon: Users, description: '명단 파일과 수신자 매핑 정보를 관리합니다.', columns: ['명단 파일', '등록 일시', '매핑 상태'] },
    { label: '인사정보 연동', path: '/hr-integration', icon: Database, description: '승인된 JDBC Driver와 인사정보 조회 설정을 관리합니다.' },
    { label: 'API 연동 설정', path: '/integrations', icon: Plug, description: 'Mock 및 Real 연결 설정과 수동 API 테스트', columns: ['연동 대상', '방식', '상태'] },
    { label: '메일 발송 설정', path: '/delivery', icon: Send, description: '현재 개발 환경에서는 메일을 발송할 수 없습니다.', columns: ['발송 방식', '사용 상태'] },
    { label: '시스템 진단 및 로그', path: '/diagnostics', icon: Stethoscope, description: '실행 상태와 마스킹된 로그 조회' },
    { label: '감사 로그', path: '/audit', icon: FileClock, description: '담당자의 작업과 처리 결과를 확인합니다.', columns: ['처리 일시', '처리자', '작업', '처리 결과'] },
  ] },
]

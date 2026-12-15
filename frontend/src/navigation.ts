import {
  Stethoscope, Database, ShieldOff, Activity, Blocks, ClipboardCheck, FileClock, FileSpreadsheet, History,
  LayoutDashboard, ListFilter, Mail, Network, Plug, Send, ShieldCheck, Users, Inbox, MailCheck, MailPlus,
  UserCog, CalendarClock, CircleHelp, ClipboardList, ListChecks, Server, Archive, Search,
  type LucideIcon,
} from 'lucide-react'

export type MenuItem = {
  label: string
  path: string
  icon: LucideIcon
  stage?: string
}

export const stages: MenuItem[] = [
  {label:'소명 검토 대기', path:'/reviews/pending', icon:ClipboardCheck, stage:'검토 대기'},
  {label:'메일 작성', path:'/reviews/compose', icon:MailPlus, stage:'메일 작성'},
  {label:'발송 대기', path:'/reviews/ready', icon:Send, stage:'발송 대기'},
  {label:'소명 진행', path:'/reviews/sent', icon:Inbox, stage:'소명 진행'},
  {label:'회신 완료', path:'/reviews/replied', icon:MailCheck, stage:'회신 완료'},
  {label:'소명 완료', path:'/reviews/completed', icon:ListChecks, stage:'소명 완료'},
  {label:'소명 제외', path:'/reviews/excluded', icon:ShieldOff, stage:'제외'},
]

export const groups: {title:string; items:MenuItem[]}[] = [
  {title:'대시보드',items:[
    {label:'소명 업무 현황',path:'/',icon:LayoutDashboard},
    {label:'서비스 상태',path:'/status',icon:Activity},
  ]},
  {title:'탐지 관리',items:[
    {label:'Offense 조회 및 수집',path:'/detections',icon:Search},
    {label:'미분류 탐지',path:'/unclassified',icon:CircleHelp},
    {label:'AQL 테스트',path:'/extraction',icon:ListFilter},
    {label:'수집 이력',path:'/collections',icon:History},
  ]},
  {title:'소명 관리',items:[
    {label:'소명 통합 목록',path:'/reviews',icon:ClipboardCheck,stage:'검토 대기'},
    {label:'전체 소명 이력',path:'/history',icon:History},
    {label:'메일 발송 이력',path:'/mail-history',icon:FileClock},
  ]},
  {title:'정책 및 템플릿',items:[
    {label:'탐지 정책 관리',path:'/policies',icon:ShieldCheck},
    {label:'메일 템플릿',path:'/templates/mail',icon:Mail},
    {label:'Excel 템플릿',path:'/templates/excel',icon:FileSpreadsheet},
  ]},
  {title:'환경 설정',items:[
    {label:'연동·보안 관리',path:'/rc2-tools',icon:ShieldCheck},
    {label:'QRadar 연결',path:'/integrations',icon:Plug},
    {label:'시스템 관리',path:'/services',icon:Blocks},
    {label:'사용자 정보',path:'/employees',icon:Users},
    {label:'로그소스 관리',path:'/sources',icon:Database},
    {label:'SMTP 설정',path:'/delivery',icon:Mail},
    {label:'JDBC 설정',path:'/hr-integration',icon:Database},
    {label:'자동 수집 설정',path:'/schedule',icon:CalendarClock},
  ]},
  {title:'운영 관리',items:[
    {label:'서비스 및 리소스 상태',path:'/operations',icon:Server},
    {label:'작업 실행 이력',path:'/jobs',icon:ClipboardList},
    {label:'관리자 및 권한',path:'/accounts',icon:UserCog},
    {label:'시스템 진단 및 로그',path:'/diagnostics',icon:Stethoscope},
    {label:'감사 로그',path:'/audit',icon:FileClock},
    {label:'백업 및 복구',path:'/backup',icon:Archive},
  ]},
]

// 이전 즐겨찾기와 화면 내 바로가기도 유지한다.
export const secondary = [
  {label:'정책별 Excel 열',path:'/excel-settings',icon:FileSpreadsheet,parent:'/templates/excel'},
  ...stages.map(item=>({...item,parent:'/reviews'})),
  {label:'전체 · 상세 검색',path:'/reviews/all',stage:'전체',icon:ClipboardCheck,parent:'/reviews'},
  {label:'전송 확인 필요',path:'/reviews/uncertain',stage:'전송 확인 필요',icon:CircleHelp,parent:'/reviews'},
  {label:'기존 처리',path:'/reviews/legacy',stage:'기존 처리',icon:History,parent:'/reviews'},
  {label:'탐지 예외 관리',path:'/exceptions',icon:ShieldOff,parent:'/policies'},
  {label:'QRadar 룰 매핑',path:'/rules',icon:Network,parent:'/policies'},
  {label:'요약 템플릿',path:'/templates/summary',icon:Mail,parent:'/templates/mail'},
]
export const routes: MenuItem[] = [...groups.flatMap(group => group.items), ...secondary]

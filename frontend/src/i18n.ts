import { ref } from 'vue'

export type Locale = 'zh-CN' | 'en'

const saved = typeof window !== 'undefined' ? window.localStorage.getItem('avatarlive-locale') : null
export const locale = ref<Locale>(saved === 'en' ? 'en' : 'zh-CN')

const zh: Record<string, string> = {
  'LIVE OPERATIONS':'直播运营控制台',
  'Backend management':'后台管理','Playback, media, rules and live event operations':'播放、素材、规则与直播事件管理','Live platform event source':'直播平台事件来源','Last message':'最近消息时间',
  'Douyin connection':'抖音弹幕连接','Connected':'已连接','Reconnecting':'重连中','Not configured':'未配置','Room':'直播间','Set DOUYINLIVE_ROOM_ID':'请配置直播间 ID',
  'Browser video preview':'浏览器视频预览','Preview of the pre-produced clip selected by the playback scheduler':'预览播放调度器当前选中的预制视频','Paused':'已暂停','Playing':'播放中','Waiting for video':'等待视频','No video is currently scheduled':'当前没有正在播放的视频','The preview will start automatically when a clip enters playback.':'当视频进入播放队列并开始播放时，预览会自动启动。','Browser preview is muted. OBS remains the official live output and handles broadcast audio.':'浏览器预览默认静音。OBS 仍负责正式直播画面和直播音频。','Current clip':'当前视频','Title':'名称','Playback source':'播放来源','Browser preview / simulation':'浏览器预览 / 模拟模式','Priority':'优先级','Preview transport':'预览传输','P0 priority interruption':'P0 高优先级插播',
  'AI-powered digital human live streaming automation':'AI 数字人直播自动化系统',
  'Backend connected':'后端已连接','Disconnected':'连接断开',
  'Pre-produced media only.':'仅播放预制视频。','This release plays existing digital-human video files. It does not generate video in real time.':'当前版本只播放已制作好的数字人视频文件，不进行实时视频生成。',
  'Player error:':'播放器错误：','Playback':'播放状态','Player engine':'播放引擎','Simulation':'模拟模式','Media assets':'媒体素材','Queued items':'队列项目','Recent events':'最近事件',
  'Now playing':'正在播放','Current playback state':'当前播放状态','Refresh':'刷新','No active clip':'当前没有播放内容','P0 overlay':'P0 会员覆盖播放','Base video continues playing underneath':'底层视频继续播放，不会暂停','Pause':'暂停','Resume':'继续播放','Skip current':'跳过当前','Clear queue':'清空队列','Retry failed':'重试失败项',
  'Playback queue':'待播放视频队列','Queue is empty':'队列为空','videos waiting':'个视频待播放','Total duration':'预计总时长','Media library':'媒体库','Pre-produced digital-human clips':'预制数字人视频片段','Scan media':'扫描媒体','Scan complete:':'扫描完成：','checked':'已检查','added':'已加入','invalid':'无效文件',
  'duration unknown':'时长未知','codec unknown':'编码未知','audio:':'音频：','no audio stream':'无音频流','Queue':'加入队列',
  'No media indexed. Put files in the media folders, then scan.':'尚未建立媒体索引。请将视频放入媒体目录后扫描。',
  'Event rules':'事件规则','Map live events to pre-produced clips and playback priority':'将直播事件映射到预制视频和播放优先级','New rule':'新建规则',
  'All platforms':'所有平台','Conditions:':'触发条件：','Required tags:':'必需标签：','Enabled':'已启用','Disabled':'已停用','Edit':'编辑','Delete':'删除','Built-in':'内置',
  'No event rules loaded':'尚未加载事件规则','Edit rule':'编辑规则','Create rule':'创建规则','Rule name':'规则名称','High value gift thanks':'高价值礼物感谢','Event type':'事件类型',
  'Gift':'礼物','Paid membership':'付费会员','Fan club join':'加入粉丝团','Super chat':'醒目留言','Song request':'点歌','Follow':'关注','Ordinary join':'普通进入','Chat':'聊天','Like':'点赞',
  'Platform':'平台','Any platform':'所有平台','Conditions JSON':'条件 JSON',
  'Keys: gift_name, membership_kind, membership_level, min_amount, max_amount, min_gift_count, text_contains.':'可用字段：gift_name、membership_kind、membership_level、min_amount、max_amount、min_gift_count、text_contains。',
  'Asset type':'素材类型','Thanks':'感谢','Welcome':'欢迎','Interaction':'互动','Song':'歌曲','Other':'其他','Standby':'待机','Playback priority':'播放优先级',
  'P0 · Highest':'P0 · 最高','P1':'P1','P2':'P2','P3 · Lowest':'P3 · 最低','Required asset tags':'素材必需标签','rocket, premium':'rocket, premium','Rule order':'规则顺序','Save changes':'保存修改','Reset':'重置',
  'Live event feed':'实时事件流','Normalized events and playback notifications':'标准化事件和播放通知','System event':'系统事件','Waiting for events':'等待事件',
  'Event audit history':'事件审计历史','Persistent event decisions from SQLite':'来自 SQLite 的持久化事件处理记录','All decisions':'所有处理结果',
  'Queued':'已入队','Unmatched':'未匹配','Rate limited':'触发频率限制','Rejected':'已拒绝','Duplicate':'重复事件','AI error':'AI 服务异常',
  'Refresh history':'刷新历史','Unknown user':'未知用户','Event key:':'事件标识：','No audit records':'暂无审计记录','Could not load event history':'无法加载事件历史',
  'Local-first':'本地优先','Pre-produced media playback':'预制视频播放',
  'Backend unavailable. Check API URL and backend status.':'后端不可用，请检查 API 地址和后端状态。',
  'Playback action failed':'播放操作失败','Media scan failed':'媒体扫描失败','Conditions must be a JSON object':'条件必须是 JSON 对象',
  'Could not save event rule':'无法保存事件规则','Conditions must contain valid JSON':'条件必须是有效的 JSON',
  'Delete rule':'删除规则','Could not delete event rule':'无法删除事件规则','Could not update event rule':'无法更新事件规则','Enable':'启用','Disable':'停用',
  'Edit asset':'编辑素材','Asset title':'素材名称','Tags':'标签','Separate tags with commas':'多个标签用英文逗号分隔',
  'Changing asset type revalidates the media file. Assets in playback cannot be edited or removed.':'修改素材分类时会重新校验视频文件。正在播放、排队或等待恢复的素材不能编辑或删除。',
  'Could not update asset':'无法更新素材','Could not delete asset':'无法删除素材','Remove asset record':'移除素材记录','The video file will be kept.':'视频文件会保留。','Cancel':'取消'
}

export function setLocale(next: Locale) {
  locale.value = next
  if (typeof window !== 'undefined') window.localStorage.setItem('avatarlive-locale', next)
}

export function t(key: string): string {
  return locale.value === 'zh-CN' ? (zh[key] || key) : key
}

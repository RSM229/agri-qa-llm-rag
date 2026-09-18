<template>
  <div class="page">
    <AppTopbar />
    <main class="body">
      <div class="header">
        <div>
          <h1>典型案例库</h1>
          <p>展示来源可追溯的专家案例与官网资料案例，帮助用户了解从症状识别到防治建议的完整过程。</p>
        </div>
        <el-input v-model="crop" clearable placeholder="按作物筛选" style="width: 220px" @keyup.enter="load(true)">
          <template #append><el-button @click="load(true)"><el-icon><Search /></el-icon></el-button></template>
        </el-input>
      </div>

      <el-alert
        v-if="filteredItems.length < items.length"
        class="data-tip"
        title="部分历史案例内容不完整，平台已自动隐藏，避免误导用户。"
        type="info"
        show-icon
        :closable="false"
      />

      <el-row v-loading="loading" :gutter="18">
        <el-col v-for="item in visibleItems" :key="item.id" :xs="24" :md="12" :lg="8">
          <el-card class="case" shadow="hover" @click="open(item)">
            <div class="tags"><el-tag type="success">{{ item.crop || '其他作物' }}</el-tag><el-tag :type="item.id.startsWith('official-') ? 'warning' : undefined">{{ item.id.startsWith('official-') ? '官网资料' : '专家已审核' }}</el-tag></div>
            <h3>{{ display(item.question, '病虫害诊断案例') }}</h3>
            <p class="symptoms">症状：{{ item.symptoms?.join('、') || '未记录' }}</p>
            <p class="result">诊断：{{ display(item.expert_diagnosis || item.final_result, '暂无诊断结果') }}</p>
            <span>{{ formatDate(item.created_at) }}</span>
          </el-card>
        </el-col>
      </el-row>

      <el-empty v-if="!loading && !visibleItems.length" description="暂无可展示的公开案例" />
      <div v-if="hasMore" class="more"><el-button @click="load(false)" :loading="loading">加载更多</el-button></div>

      <el-dialog v-model="visible" title="案例详情" width="700px">
        <template v-if="active">
          <el-descriptions :column="1" border>
            <el-descriptions-item label="作物">{{ active.crop || '未记录' }}</el-descriptions-item>
            <el-descriptions-item label="症状">{{ active.symptoms?.join('、') || '未记录' }}</el-descriptions-item>
            <el-descriptions-item label="AI 初判">{{ active.ai_diagnosis || '未记录' }}</el-descriptions-item>
            <el-descriptions-item label="专家诊断">{{ display(active.expert_diagnosis || active.final_result, '未记录') }}</el-descriptions-item>
            <el-descriptions-item label="防治效果/方案"><span class="pre">{{ active.treatment_result || '未记录' }}</span></el-descriptions-item>
            <el-descriptions-item v-if="active.source_url" label="资料来源"><a :href="active.source_url" target="_blank" rel="noopener noreferrer">{{ active.source_title || active.source_url }}</a></el-descriptions-item>
          </el-descriptions>
          <el-alert class="tip" title="案例仅供相似症状参考，不可替代现场诊断。" type="warning" show-icon :closable="false" />
        </template>
      </el-dialog>
    </main>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Search } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import AppTopbar from '@/components/AppTopbar.vue'
import { caseApi } from '@/api'
import type { CaseRecord } from '@/types'

const items = ref<CaseRecord[]>([])
const crop = ref('')
const loading = ref(false)
const hasMore = ref(false)
const visible = ref(false)
const active = ref<CaseRecord | null>(null)

// 公开官网资料案例：用于展示可追溯的农业知识，不冒充真实专家审核个案。
const demoCases: CaseRecord[] = [
  {
    id: 'official-rice-planthopper', crop: '水稻', question: '水稻田虫量增加、叶片出现黄化，如何排查稻飞虱？', symptoms: ['稻丛基部虫量增加', '叶片黄化或生长受抑'], images: [], ai_diagnosis: '官网资料对象：稻飞虱', expert_diagnosis: '官网资料案例：需结合田间虫量、生育期和当地测报结果判断，不应仅凭单一症状确诊。', final_result: '', treatment_result: '加强灯下和田间监测，适时浅水勤灌、晒田，达到当地防治指标后按登记药剂和标签规范处置。', status: 'official', created_at: '2026-08-17', source_title: '湖南省农业农村厅：当前水稻稻飞虱防控技术指导意见', source_url: 'https://agri.hunan.gov.cn/ztzl/njdkt/lycy/202608/t20260825_34050091.html', source_kind: 'official_guidance'
  },
  {
    id: 'official-rice-blast', crop: '水稻', question: '水稻叶片出现梭形病斑，怎样初步判断稻瘟病风险？', symptoms: ['叶片出现暗绿色水渍状或梭形斑', '阴雨高湿后症状加重'], images: [], ai_diagnosis: '官网资料对象：稻瘟病', expert_diagnosis: '官网资料案例：梭形病斑可作为初步线索，还需结合生育期、气象和田间调查复核。', final_result: '', treatment_result: '做好种子和田间管理，关注低温高湿、连续阴雨等诱发条件，防治时遵循当地植保方案和农药标签。', status: 'official', created_at: '2025-08-09', source_title: '全国农业技术推广服务中心：2024年水稻重大病虫害防控技术方案', source_url: 'https://www.agri.cn/sc/nszd/202403/t20240308_8614247.htm', source_kind: 'official_guidance'
  },
  {
    id: 'official-tomato-leafminer', crop: '番茄', question: '番茄叶片出现潜道或蛀果，如何排查番茄潜叶蛾？', symptoms: ['叶片出现潜道', '幼虫危害叶片或果实'], images: [], ai_diagnosis: '官网资料对象：番茄潜叶蛾', expert_diagnosis: '官网资料案例：应结合诱捕监测、幼虫潜道和作物生育期综合判断。', final_result: '', treatment_result: '优先采用防虫网、清洁田园、性诱监测和生物防治；必要时选择在番茄上登记的药剂并严格执行安全间隔期。', status: 'official', created_at: '2024-03-26', source_title: '全国农业技术推广服务中心：2024年番茄潜叶蛾绿色防控技术方案', source_url: 'https://www.agri.cn/sc/nszd/202403/t20240326_8619659.htm', source_kind: 'official_guidance'
  },
  {
    id: 'official-tomato-disease', crop: '番茄', question: '设施番茄出现灰霉病、叶霉病或病毒病症状，如何综合防控？', symptoms: ['设施栽培环境湿度较高', '叶片或果实出现病斑、霉层或异常症状'], images: [], ai_diagnosis: '官网资料对象：设施番茄主要病害', expert_diagnosis: '官网资料案例：不同病害症状可能相似，需结合病斑、霉层、温湿度和栽培管理复核。', final_result: '', treatment_result: '采取健康栽培、生态调控、理化诱控和生物防治等综合措施，具体用药以当地登记信息和标签为准。', status: 'official', created_at: '2025-02-28', source_title: '全国农业技术推广服务中心：2025年园艺作物重大病虫害防控技术方案', source_url: 'https://www.agri.cn/zx/zxfb/202502/t20250228_8715479.htm', source_kind: 'official_guidance'
  },
  {
    id: 'official-citrus-pest', crop: '柑橘', question: '柑橘新梢和幼果期虫害增多，如何开展综合防控？', symptoms: ['新梢或幼果期出现虫害', '叶片或果面出现病斑、虫害痕迹'], images: [], ai_diagnosis: '官网资料对象：柑橘木虱等害虫及多种病害', expert_diagnosis: '官网资料案例：应结合新梢、花蕾、幼果症状和当地发生情况进行鉴别。', final_result: '', treatment_result: '做好冬季清园、病虫枝清理和田间监测，按物候期选择综合防控措施，严格遵守农药登记范围和安全间隔期。', status: 'official', created_at: '2025-02-28', source_title: '全国农业技术推广服务中心：2025年园艺作物重大病虫害防控技术方案', source_url: 'https://www.agri.cn/zx/zxfb/202502/t20250228_8715479.htm', source_kind: 'official_guidance'
  },
  {
    id: 'official-corn-pest', crop: '玉米', question: '玉米苗期或生长期出现虫害、叶斑或锈病症状，如何排查？', symptoms: ['叶片受害或出现病斑', '田间出现鳞翅目幼虫或虫口增加'], images: [], ai_diagnosis: '官网资料对象：玉米螟、粘虫、草地贪夜蛾及叶部病害', expert_diagnosis: '官网资料案例：应根据虫体、危害部位、发生期和田间调查区分病虫害类型。', final_result: '', treatment_result: '加强监测，优先采用农业、物理、生物和理化诱控，达到当地指标后按规范进行防治。', status: 'official', created_at: '2023-11-01', source_title: '全国农业技术推广服务中心：2023年玉米重大病虫害防控技术方案', source_url: 'https://www.agri.cn/sc/nszd/202311/P020250513351415641572.pdf', source_kind: 'official_guidance'
  },
  {
    id: 'official-wheat-stem-rot', crop: '小麦', question: '小麦出现白穗或茎基部异常，如何排查茎基腐病风险？', symptoms: ['田间出现白穗', '茎基部或根部异常'], images: [], ai_diagnosis: '官网资料对象：小麦茎基腐病', expert_diagnosis: '官网资料案例：白穗等症状需要结合根茎部、土壤和田间分布进行复核。', final_result: '', treatment_result: '做好轮作、清洁田园、深翻和种子处理等综合措施，具体方案应结合当地植保部门指导。', status: 'official', created_at: '2026-04-27', source_title: '中国农业农村信息网：生态防控，守护绿色粮仓', source_url: 'https://www.agri.cn/zx/xxlb/hb/202604/t20260427_8831491.htm', source_kind: 'official_case'
  },
  {
    id: 'official-rapeseed-sclerotinia', crop: '油菜', question: '油菜花期病害风险升高，如何识别和防控菌核病？', symptoms: ['花期湿度较大', '茎秆或叶片出现病害迹象'], images: [], ai_diagnosis: '官网资料对象：油菜菌核病', expert_diagnosis: '官网资料案例：应结合花期、湿度、茎秆和叶片症状综合判断。', final_result: '', treatment_result: '加强田间监测和通风排湿，在关键时期结合当地技术意见开展综合防控，避免盲目用药。', status: 'official', created_at: '2026-03-18', source_title: '全国乡村振兴宣传教育网：油菜菌核病绿色防控资料', source_url: 'https://npecrr.agri.cn/zcfg/jdsd/202603/t20260318_470174.htm', source_kind: 'official_case'
  },
  {
    id: 'official-wheat-rust', crop: '小麦', question: '小麦叶片出现黄色条状病斑，如何排查条锈病？', symptoms: ['叶片出现黄色条状病斑', '病害可能形成发病中心'], images: [], ai_diagnosis: '官网资料对象：小麦条锈病', expert_diagnosis: '官网资料案例：需结合病斑形态、发生区域和田间调查复核。', final_result: '', treatment_result: '加强监测，发现发病中心及时采取“带药侦查、打点保面”等措施，具体用药遵循当地方案。', status: 'official', created_at: '2024-03-28', source_title: '全国农业技术推广服务中心：小麦“三病一虫”防控技术要点', source_url: 'https://www.agri.cn/zx/zxfb/202403/t20240328_8620274.htm', source_kind: 'official_guidance'
  },
  {
    id: 'official-wheat-fusarium', crop: '小麦', question: '小麦抽穗扬花期遇连续阴雨，如何预防赤霉病？', symptoms: ['抽穗扬花期连续阴雨', '田间湿度较高'], images: [], ai_diagnosis: '官网资料对象：小麦赤霉病', expert_diagnosis: '官网资料案例：赤霉病应结合品种、花期天气和田间长势开展风险判断。', final_result: '', treatment_result: '抓住齐穗至扬花初期等关键时期主动预防，足量用药并按标签和当地植保规范执行。', status: 'official', created_at: '2025-02-28', source_title: '全国农技推广服务中心：2025年小麦春季重大病虫害防控技术方案', source_url: 'https://www.agri.cn/zx/zxfb/202502/t20250228_8715477.htm', source_kind: 'official_guidance'
  },
  {
    id: 'official-wheat-aphid', crop: '小麦', question: '小麦灌浆期穗部蚜虫增多，如何判断是否需要防治？', symptoms: ['穗部蚜虫数量增加', '植株灌浆期长势受影响'], images: [], ai_diagnosis: '官网资料对象：小麦蚜虫', expert_diagnosis: '官网资料案例：需结合百株蚜量、发生程度和生育期判断。', final_result: '', treatment_result: '加强田间调查，达到当地防治指标后及时处置，药剂选择和安全间隔期以标签为准。', status: 'official', created_at: '2022-10-13', source_title: '全国农业技术推广服务中心：2022—2023年度小麦主要病虫害全程防控技术方案', source_url: 'https://www.agri.cn/sc/nszd/202210/t20221013_8125529.htm', source_kind: 'official_guidance'
  },
  {
    id: 'official-soybean-rootrot', crop: '大豆', question: '大豆苗期生长不良、根部异常，如何排查根腐病？', symptoms: ['苗期生长弱', '根部颜色或组织异常'], images: [], ai_diagnosis: '官网资料对象：大豆根腐病', expert_diagnosis: '官网资料案例：需结合根部症状、土壤条件和田间分布复核。', final_result: '', treatment_result: '选用适宜品种，做好种子处理和健康栽培，结合农业、生物和科学用药措施综合防控。', status: 'official', created_at: '2025-02-28', source_title: '全国农技推广服务中心：2025年大豆病虫害防控技术方案', source_url: 'https://www.agri.cn/sc/nszd/202502/t20250228_8758866.htm', source_kind: 'official_guidance'
  },
  {
    id: 'official-soybean-pest', crop: '大豆', question: '大豆叶片被取食、田间虫口增加，如何开展监测？', symptoms: ['叶片出现取食痕迹', '田间虫口数量上升'], images: [], ai_diagnosis: '官网资料对象：大豆甜菜夜蛾、点蜂缘蝽等害虫', expert_diagnosis: '官网资料案例：需结合虫体、受害部位和发生期进行鉴别。', final_result: '', treatment_result: '加强田间监测，综合应用生态调控、理化诱控、生物防治和科学用药。', status: 'official', created_at: '2025-02-28', source_title: '全国农技推广服务中心：2025年大豆病虫害防控技术方案', source_url: 'https://www.agri.cn/sc/nszd/202502/t20250228_8758866.htm', source_kind: 'official_guidance'
  },
  {
    id: 'official-peanut-disease', crop: '花生', question: '花生根部或茎基部异常，如何排查土传病害？', symptoms: ['根部或茎基部异常', '田间出现缺苗或长势不齐'], images: [], ai_diagnosis: '官网资料对象：花生主要土传病害', expert_diagnosis: '官网资料案例：需结合根茎症状、土壤和前茬作物综合判断。', final_result: '', treatment_result: '采用选种、拌种、起垄、轮作和适期收获等综合措施，具体方案以当地技术意见为准。', status: 'official', created_at: '2024-04-28', source_title: '农业农村部：2024年农业重大引领性技术附件', source_url: 'https://www.agri.cn/zx/hxgg/202404/P020240428791848831655.pdf', source_kind: 'official_guidance'
  },
  {
    id: 'official-cucumber-disease', crop: '黄瓜', question: '设施黄瓜叶片出现病斑、霉层，如何排查病害风险？', symptoms: ['设施内湿度较高', '叶片出现病斑或霉层'], images: [], ai_diagnosis: '官网资料对象：设施蔬菜主要病害', expert_diagnosis: '官网资料案例：不同病害症状可能相似，需结合霉层、湿度和栽培条件复核。', final_result: '', treatment_result: '加强通风排湿和清洁田园，采用健康栽培、生物防治和科学用药等综合措施。', status: 'official', created_at: '2023-03-01', source_title: '全国农技中心：2023年园艺作物重大病虫害防控技术方案', source_url: 'https://www.agri.cn/sc/nszd/202303/P020231128628616470747.pdf', source_kind: 'official_guidance'
  },
  {
    id: 'official-vegetable-aphid', crop: '蔬菜', question: '蔬菜嫩叶卷曲并有小型害虫，如何排查蚜虫或粉虱？', symptoms: ['嫩叶卷曲', '叶背有小型害虫'], images: [], ai_diagnosis: '官网资料对象：蚜虫、粉虱等蔬菜害虫', expert_diagnosis: '官网资料案例：需观察叶背虫体、蜜露和成虫活动特征。', final_result: '', treatment_result: '使用防虫网和黄板等进行监测与阻隔，保护天敌，必要时按登记药剂和标签规范处理。', status: 'official', created_at: '2025-02-28', source_title: '全国农技推广服务中心：2025年园艺作物重大病虫害防控技术方案', source_url: 'https://www.agri.cn/zx/zxfb/202502/t20250228_8715479.htm', source_kind: 'official_guidance'
  },
  {
    id: 'official-rice-sheath-blight', crop: '水稻', question: '水稻近水面叶鞘出现云纹状病斑，如何排查纹枯病？', symptoms: ['叶鞘出现云纹状病斑', '田间郁闭、湿度偏高'], images: [], ai_diagnosis: '官网资料对象：水稻纹枯病', expert_diagnosis: '官网资料案例：应结合病斑位置、群体密度和田间湿度复核。', final_result: '', treatment_result: '合理密植、科学肥水管理和及时监测，达到当地指标后按植保方案防治。', status: 'official', created_at: '2024-03-08', source_title: '全国农业技术推广服务中心：2024年水稻重大病虫害防控技术方案', source_url: 'https://www.agri.cn/sc/nszd/202403/t20240308_8614247.htm', source_kind: 'official_guidance'
  },
  {
    id: 'official-corn-fall-armyworm', crop: '玉米', question: '玉米叶片出现缺刻和虫粪，如何排查草地贪夜蛾？', symptoms: ['叶片出现缺刻', '心叶或叶腋有虫粪'], images: [], ai_diagnosis: '官网资料对象：草地贪夜蛾', expert_diagnosis: '官网资料案例：需结合幼虫形态、危害部位和田间虫情进行复核。', final_result: '', treatment_result: '加强成虫和幼虫监测，优先采用诱捕、生物防治和精准用药，按当地防控指标实施。', status: 'official', created_at: '2023-11-01', source_title: '全国农业技术推广服务中心：2023年玉米重大病虫害防控技术方案', source_url: 'https://www.agri.cn/sc/nszd/202311/P020250513351415641572.pdf', source_kind: 'official_guidance'
  },
  {
    id: 'official-tomato-whitefly', crop: '番茄', question: '番茄叶背有小白虫，如何排查烟粉虱？', symptoms: ['叶背有白色小型成虫或若虫', '叶片可能出现黄化'], images: [], ai_diagnosis: '官网资料对象：烟粉虱', expert_diagnosis: '官网资料案例：需结合叶背虫态、蜜露和设施环境综合判断。', final_result: '', treatment_result: '使用防虫网、黄板和合理通风等措施监测和阻隔，必要时采用轮换用药。', status: 'official', created_at: '2025-02-28', source_title: '全国农业技术推广服务中心：2025年园艺作物重大病虫害防控技术方案', source_url: 'https://www.agri.cn/zx/zxfb/202502/t20250228_8715479.htm', source_kind: 'official_guidance'
  },
  {
    id: 'official-rice-leaf-folder', crop: '水稻', question: '水稻叶片出现纵向卷叶，如何排查稻纵卷叶螟？', symptoms: ['叶片纵向卷曲', '叶肉可能被取食形成白条'], images: [], ai_diagnosis: '官网资料对象：稻纵卷叶螟', expert_diagnosis: '官网资料案例：需结合卷叶特征、幼虫和田间虫情进行复核。', final_result: '', treatment_result: '加强田间监测，保护寄生蜂等天敌，达到当地防治指标后按登记药剂和标签规范处置。', status: 'official', created_at: '2025-02-28', source_title: '全国农技推广服务中心：2025年粮食作物重大病虫害防控技术方案', source_url: 'https://www.agri.cn/zx/zxfb/202502/t20250228_8715477.htm', source_kind: 'official_guidance'
  }
]

const isCorrupted = (value?: string) => {
  if (!value) return false
  return /\?{2,}|锟|�|妗|鐥|璇|鎴|鍒|闂/.test(value)
}
const filteredItems = computed(() => items.value.filter((item) => {
  const text = [item.question, item.crop, item.expert_diagnosis, item.final_result, ...(item.symptoms || [])].filter(Boolean).join(' ')
  return !isCorrupted(text)
}))
const visibleItems = computed(() => {
  const demos = crop.value
    ? demoCases.filter(item => item.crop.includes(crop.value))
    : demoCases
  return [...filteredItems.value, ...demos]
})
const display = (value: string | undefined, fallback: string) => value && !isCorrupted(value) ? value : fallback

const load = async (reset = true) => {
  if (loading.value) return
  if (reset) items.value = []
  loading.value = true
  try {
    const res = await caseApi.list({ crop: crop.value || undefined, skip: items.value.length, limit: 18 })
    items.value.push(...res)
    hasMore.value = res.length === 18
  } catch {
    ElMessage.error('案例加载失败')
  } finally {
    loading.value = false
  }
}
const open = async (row: CaseRecord) => {
  if (row.id.startsWith('official-')) {
    active.value = row
    visible.value = true
    return
  }
  try {
    active.value = await caseApi.get(row.id)
    visible.value = true
  } catch {
    ElMessage.error('案例详情加载失败')
  }
}
const formatDate = (value: string) => new Date(value).toLocaleDateString('zh-CN')
load()
</script>

<style scoped>
.page{min-height:100vh;background:var(--ag-bg)}.body{max-width:1200px;margin:auto;padding:24px 20px}.header{display:flex;justify-content:space-between;align-items:end;margin-bottom:22px}.header h1{margin:0;color:var(--ag-text)}.header p{color:var(--ag-text-2)}.data-tip{margin:-8px 0 18px}.case{height:220px;margin-bottom:18px;cursor:pointer}.tags{display:flex;gap:8px}.case h3{line-height:1.5}.case p{color:#59635d;font-size:14px}.case .result{color:var(--ag-primary);font-weight:600}.case span{font-size:12px;color:#999}.more{text-align:center}.pre{white-space:pre-wrap}.tip{margin-top:16px}@media(max-width:640px){.header{display:block}.header .el-input{width:100%!important}}
</style>

<template>
  <div class="admin-page">
    <AppTopbar />
    <div class="page-body">
      <div class="page-header">
        <h1><el-icon><Setting /></el-icon> 系统管理</h1>
        <p>用户管理、知识审核、系统监控等管理功能</p>
      </div>

      <el-tabs v-model="activeTab" class="admin-tabs">
      <!-- 用户管理 -->
      <el-tab-pane label="用户管理" name="users">
        <el-card>
          <div class="card-toolbar">
            <el-input v-model="userFilters.keyword" placeholder="搜索用户名/邮箱" clearable style="width: 250px" @keyup.enter="loadUsers" />
            <el-select v-model="userFilters.role" placeholder="全部角色" clearable style="width: 150px">
              <el-option label="普通用户" value="user" />
              <el-option label="专家" value="expert" />
              <el-option label="管理员" value="admin" />
            </el-select>
            <el-button @click="loadUsers"><el-icon><Search /></el-icon> 搜索</el-button>
            <el-button @click="showInvitationDialog = true">签发注册邀请</el-button>
            <el-button @click="showCreateUserDialog = true" type="primary"><el-icon><Plus /></el-icon> 新增用户</el-button>
          </div>

          <el-table v-loading="usersLoading" :data="users" border stripe style="width: 100%">
            <el-table-column prop="username" label="用户名" width="150" />
            <el-table-column prop="email" label="邮箱" width="200" />
            <el-table-column label="角色" width="100">
              <template #default="scope">
                <el-tag :type="getRoleType(scope.row.role)">{{ getRoleLabel(scope.row.role) }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="region" label="地区" width="150" />
            <el-table-column label="常用作物" width="200">
              <template #default="scope">
                <el-tag v-for="c in scope.row.crops" :key="c" size="small" style="margin: 2px;">{{ c }}</el-tag>
                <span v-if="!scope.row.crops.length" style="color: #999;">未设置</span>
              </template>
            </el-table-column>
            <el-table-column label="创建时间" width="180">
              <template #default="scope">{{ formatDateTime(scope.row.created_at) }}</template>
            </el-table-column>
            <el-table-column label="操作" width="200" fixed="right">
              <template #default="scope">
                <el-button size="small" @click="editUser(scope.row)"><el-icon><Edit /></el-icon></el-button>
                <el-button size="small" type="danger" @click="deleteUser(scope.row.id, scope.row.username)"><el-icon><Delete /></el-icon></el-button>
                <el-button size="small" @click="resetUserPassword(scope.row.id)"><el-icon><Lock /></el-icon> 重置密码</el-button>
              </template>
            </el-table-column>
          </el-table>

          <el-pagination v-if="usersTotal > pageSize" background layout="prev, pager, next, total" :total="usersTotal" :page-size="pageSize" @current-change="handleUsersPageChange" />
        </el-card>
      </el-tab-pane>

      <!-- 知识审核 -->
      <el-tab-pane label="知识审核" name="knowledge">
        <el-card>
          <div class="card-toolbar">
            <el-select v-model="knowledgeFilters.status" placeholder="审核状态" clearable style="width: 150px" @change="searchKnowledge">
              <el-option label="待审核" value="draft" />
              <el-option label="已发布" value="published" />
              <el-option label="已归档" value="archived" />
            </el-select>
            <el-select v-model="knowledgeFilters.category" placeholder="分类" clearable style="width: 150px" @change="searchKnowledge">
              <el-option v-for="c in categories.categories" :key="c" :label="c" :value="c" />
            </el-select>
            <el-button @click="searchKnowledge"><el-icon><Search /></el-icon> 搜索</el-button>
          </div>

          <el-table v-loading="knowledgeLoading" :data="knowledgeList" border stripe style="width: 100%">
            <el-table-column prop="title" label="标题" min-width="200" />
            <el-table-column label="分类" width="100">
              <template #default="scope">
                <el-tag :type="getCategoryType(scope.row.category)">{{ scope.row.category }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="作物/病虫害" width="200">
              <template #default="scope">
                <span v-if="scope.row.crop">{{ scope.row.crop }}</span>
                <span v-if="scope.row.pest_disease"> / {{ scope.row.pest_disease }}</span>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="100">
              <template #default="scope">
                <el-tag :type="getStatusType(scope.row.status)">{{ getStatusLabel(scope.row.status) }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="作者" width="120">
              <template #default="scope">{{ scope.row.author || '未知' }}</template>
            </el-table-column>
            <el-table-column label="浏览/版本" width="120">
              <template #default="scope">{{ scope.row.view_count }} / v{{ scope.row.version }}</template>
            </el-table-column>
            <el-table-column label="更新时间" width="180">
              <template #default="scope">{{ formatDateTime(scope.row.updated_at) }}</template>
            </el-table-column>
            <el-table-column label="操作" width="250" fixed="right">
              <template #default="scope">
                <el-button size="small" @click="viewKnowledgeDetail(scope.row)"><el-icon><View /></el-icon></el-button>
                <el-button size="small" type="primary" v-if="scope.row.status === 'draft' && authStore.isAdmin" @click="approveKnowledge(scope.row.id)">审核通过</el-button>
                <el-button size="small" v-if="scope.row.status === 'draft'" @click="rejectKnowledge(scope.row.id)">退回</el-button>
                <el-button size="small" type="danger" @click="deleteKnowledge(scope.row.id)"><el-icon><Delete /></el-icon></el-button>
              </template>
            </el-table-column>
          </el-table>

          <el-pagination v-if="knowledgeTotal > pageSize" background layout="prev, pager, next, total" :total="knowledgeTotal" :page-size="pageSize" @current-change="handleKnowledgePageChange" />
        </el-card>
      </el-tab-pane>

      <!-- 系统监控 -->
      <el-tab-pane label="系统监控" name="monitor">
        <StatsCharts :system-stats="rawSystemStats" :feedback-stats="feedbackStats" />

        <el-row :gutter="20">
          <el-col :span="24" :md="12" :lg="6" v-for="(stat, idx) in systemStats" :key="idx">
            <el-card class="stat-card">
              <div class="stat-icon" :class="stat.iconClass">
                <el-icon><component :is="stat.icon" /></el-icon>
              </div>
              <div class="stat-content">
                <p class="stat-label">{{ stat.label }}</p>
                <p class="stat-value">{{ stat.value }}</p>
              </div>
            </el-card>
          </el-col>
        </el-row>

        <el-row :gutter="20" style="margin-top: 20px;">
          <el-col :span="24" :lg="14">
            <el-card>
              <template #header>
                <h4>系统日志</h4>
              </template>
              <el-table v-loading="logsLoading" :data="systemLogs" border stripe style="width: 100%">
                <el-table-column prop="level" label="级别" width="80">
                  <template #default="scope">
                    <el-tag :type="getLogLevelType(scope.row.level)">{{ scope.row.level.toUpperCase() }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="module" label="模块" width="120" />
                <el-table-column prop="message" label="消息" min-width="300" show-overflow-tooltip />
                <el-table-column prop="user_id" label="用户ID" width="150" />
                <el-table-column label="时间" width="180">
                  <template #default="scope">{{ formatDateTime(scope.row.created_at) }}</template>
                </el-table-column>
              </el-table>
            </el-card>
          </el-col>

          <el-col :span="24" :lg="10">
            <el-card>
              <template #header>
                <h4>AI 服务状态</h4>
              </template>
              <div class="service-status">
                <div v-for="s in aiServices" :key="s.name" class="service-item">
                  <div class="service-info">
                    <el-icon><component :is="s.icon" /></el-icon>
                    <span>{{ s.name }}</span>
                  </div>
                  <el-tag :type="s.status ? 'success' : 'danger'">{{ s.status ? '正常' : '未配置' }}</el-tag>
                </div>
              </div>
            </el-card>

            <el-card style="margin-top: 20px;">
              <template #header>
                <h4>快速操作</h4>
              </template>
              <div class="quick-actions">
                <el-button block @click="rebuildVectorIndex"><el-icon><Refresh /></el-icon> 重建向量索引</el-button>
                <el-button block @click="clearSystemCache"><el-icon><Delete /></el-icon> 清理系统缓存</el-button>
                <el-button block type="danger" @click="restartServices"><el-icon><Refresh /></el-icon> 重启 AI 服务</el-button>
              </div>
            </el-card>
          </el-col>
        </el-row>
      </el-tab-pane>

      <!-- 反馈管理 -->
      <el-tab-pane label="用户反馈" name="feedback">
        <el-card>
          <el-table v-loading="feedbackLoading" :data="feedbackList" border stripe style="width: 100%">
            <el-table-column prop="id" label="ID" width="120" />
            <el-table-column label="评分" width="80">
              <template #default="scope">
                <el-rate v-model="scope.row.rating" disabled show-score />
              </template>
            </el-table-column>
            <el-table-column prop="category" label="类别" width="120" />
            <el-table-column prop="comment" label="反馈内容" min-width="300" show-overflow-tooltip />
            <el-table-column label="用户" width="150">
              <template #default="scope">{{ scope.row.user_id }}</template>
            </el-table-column>
            <el-table-column label="时间" width="180">
              <template #default="scope">{{ formatDateTime(scope.row.created_at) }}</template>
            </el-table-column>
            <el-table-column label="状态" width="100">
              <template #default="scope">
                <el-tag :type="scope.row.status === 'resolved' ? 'success' : scope.row.status === 'reviewing' ? 'warning' : 'info'">
                  {{ scope.row.status === 'resolved' ? '已处理' : scope.row.status === 'reviewing' ? '处理中' : '已提交' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="100">
              <template #default="scope">
                <el-button size="small" type="primary" @click="openFeedback(scope.row)">处理</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-tab-pane>

      <!-- 专家审核 -->
      <el-tab-pane label="专家审核" name="expert">
        <el-card>
          <div class="card-toolbar">
            <el-button @click="loadPendingDiagnoses"><el-icon><Refresh /></el-icon> 刷新</el-button>
            <span style="color: #999; font-size: 13px;">对 AI 诊断进行人工校正，形成高质量案例并沉淀到案例库</span>
          </div>
          <el-table v-loading="expertLoading" :data="pendingDiagnoses" border stripe style="width: 100%">
            <el-table-column prop="crop" label="作物" width="100" />
            <el-table-column label="症状描述" min-width="220">
              <template #default="scope">
                <el-tag v-for="s in scope.row.symptoms" :key="s" size="small" style="margin: 2px;">{{ s }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="final_diagnosis" label="AI 诊断" min-width="240" show-overflow-tooltip />
            <el-table-column label="可信度" width="100">
              <template #default="scope">{{ scope.row.confidence ? (scope.row.confidence * 100).toFixed(0) + '%' : '-' }}</template>
            </el-table-column>
            <el-table-column label="时间" width="180">
              <template #default="scope">{{ formatDateTime(scope.row.created_at) }}</template>
            </el-table-column>
            <el-table-column label="操作" width="120" fixed="right">
              <template #default="scope">
                <el-button size="small" type="primary" @click="openReview(scope.row)">审核</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-tab-pane>

      <!-- 知识来源 -->
      <el-tab-pane label="知识来源" name="sources">
        <el-card>
          <div class="card-toolbar">
            <el-button type="primary" @click="openSourceDialog()"><el-icon><Plus /></el-icon> 新增来源</el-button>
          </div>
          <el-table v-loading="sourcesLoading" :data="sources" border stripe style="width: 100%">
            <el-table-column prop="name" label="来源名称" min-width="180" />
            <el-table-column prop="publisher" label="发布机构" width="180" />
            <el-table-column prop="url" label="链接" min-width="200" show-overflow-tooltip />
            <el-table-column label="可信度" width="160">
              <template #default="scope"><el-rate :model-value="scope.row.reliability" disabled /></template>
            </el-table-column>
            <el-table-column label="操作" width="160" fixed="right">
              <template #default="scope">
                <el-button size="small" @click="openSourceDialog(scope.row)"><el-icon><Edit /></el-icon></el-button>
                <el-button size="small" type="danger" @click="removeSource(scope.row.id)"><el-icon><Delete /></el-icon></el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-tab-pane>
    </el-tabs>

    <!-- 新增/编辑用户弹窗 -->
    <el-dialog v-model="showInvitationDialog" title="签发一次性注册邀请" width="500px">
      <p>邀请码仅可用于下方用户名和邮箱，有效期24小时。请通过可信渠道交给本人。</p>
      <el-form label-width="100px">
        <el-form-item label="用户名"><el-input v-model="invitationForm.username" /></el-form-item>
        <el-form-item label="邮箱（选填）"><el-input v-model="invitationForm.email" /></el-form-item>
        <el-form-item v-if="issuedInvitation" label="邀请码"><el-input v-model="issuedInvitation" readonly type="password" show-password /></el-form-item>
      </el-form>
      <template #footer><el-button @click="showInvitationDialog = false">关闭</el-button><el-button type="primary" :loading="issuingInvitation" @click="issueInvitation">签发邀请码</el-button></template>
    </el-dialog>
    <el-dialog v-model="showCreateUserDialog" :title="editingUser ? '编辑用户' : '新增用户'" width="500px">
      <el-form :model="userForm" label-width="100px" ref="userFormRef">
        <el-form-item label="用户名" prop="username">
          <el-input v-model="userForm.username" :disabled="editingUser" placeholder="请输入用户名" />
        </el-form-item>
        <el-form-item label="邮箱" prop="email">
          <el-input v-model="userForm.email" placeholder="请输入邮箱" />
        </el-form-item>
        <el-form-item label="密码" prop="password" v-if="!editingUser">
          <el-input v-model="userForm.password" type="password" placeholder="请输入密码（至少8个字符）" show-password />
        </el-form-item>
        <el-form-item label="角色" prop="role">
          <el-select v-model="userForm.role" placeholder="请选择角色" style="width: 100%">
            <el-option label="普通用户" value="user" />
            <el-option label="专家" value="expert" />
            <el-option label="管理员" value="admin" />
          </el-select>
        </el-form-item>
        <el-form-item label="地区" prop="region">
          <el-input v-model="userForm.region" placeholder="请输入地区" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showCreateUserDialog = false">取消</el-button>
        <el-button type="primary" :loading="submittingUser" @click="submitUser">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showFeedbackDialog" title="处理用户反馈" width="560px">
      <el-form :model="feedbackForm" label-position="top">
        <el-form-item label="用户反馈">
          <el-input :model-value="activeFeedback?.comment || '未填写说明'" type="textarea" :rows="3" disabled />
        </el-form-item>
        <el-form-item label="处理状态">
          <el-radio-group v-model="feedbackForm.status">
            <el-radio value="submitted">已提交</el-radio>
            <el-radio value="reviewing">处理中</el-radio>
            <el-radio value="resolved">已处理</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="回复用户">
          <el-input v-model="feedbackForm.reply" type="textarea" :rows="4" placeholder="说明处理结果或知识修订情况" />
        </el-form-item>
      </el-form>
      <template #footer><el-button @click="showFeedbackDialog=false">取消</el-button><el-button type="primary" :loading="feedbackSubmitting" @click="submitFeedback">保存</el-button></template>
    </el-dialog>

    <!-- 重置密码弹窗 -->
    <el-dialog v-model="showResetPwdDialog" title="重置用户密码" width="400px">
      <el-form :model="resetPwdForm" label-width="100px" ref="resetPwdFormRef">
        <el-form-item label="新密码" prop="password">
          <el-input v-model="resetPwdForm.password" type="password" placeholder="请输入新密码（至少8个字符）" show-password />
        </el-form-item>
        <el-form-item label="确认密码" prop="confirmPassword">
          <el-input v-model="resetPwdForm.confirmPassword" type="password" placeholder="请再次输入" show-password />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showResetPwdDialog = false">取消</el-button>
        <el-button type="primary" :loading="resettingPwd" @click="confirmResetPwd">确定</el-button>
      </template>
    </el-dialog>

    <!-- 知识详情弹窗 -->
    <el-dialog v-model="showKnowledgeDetailDialog" :title="detailKnowledge?.title || '知识详情'" width="800px">
      <div v-if="detailKnowledge" class="knowledge-detail">
        <div class="detail-meta">
          <el-tag :type="getCategoryType(detailKnowledge.category)">{{ detailKnowledge.category }}</el-tag>
          <el-tag v-if="detailKnowledge.crop">{{ detailKnowledge.crop }}</el-tag>
          <el-tag v-if="detailKnowledge.pest_disease">{{ detailKnowledge.pest_disease }}</el-tag>
          <el-tag :type="getStatusType(detailKnowledge.status)">{{ getStatusLabel(detailKnowledge.status) }}</el-tag>
        </div>
        <div class="detail-info">
          <p><strong>作者：</strong>{{ detailKnowledge.author || '未知' }}</p>
          <p><strong>来源：</strong>{{ detailKnowledge.source || '未知' }}</p>
          <p><strong>版本：</strong>v{{ detailKnowledge.version }}</p>
          <p><strong>浏览：</strong>{{ detailKnowledge.view_count }}</p>
        </div>
        <el-divider />
        <div class="detail-content" v-html="formatContent(detailKnowledge.content)"></div>
      </div>
      <template #footer>
        <el-button @click="showKnowledgeDetailDialog = false">关闭</el-button>
      </template>
    </el-dialog>

    <!-- 专家审核弹窗 -->
    <el-dialog v-model="showReviewDialog" title="专家审核与纠错" width="640px">
      <el-form :model="reviewForm" label-width="110px">
        <el-form-item label="AI 原诊断">
          <div class="readonly-diagnosis">{{ reviewingCase?.final_diagnosis || '无' }}</div>
        </el-form-item>
        <el-form-item label="专家诊断">
          <el-input v-model="reviewForm.final_diagnosis" type="textarea" :rows="3" placeholder="请给出权威诊断结果" />
        </el-form-item>
        <el-form-item label="防治建议">
          <el-input v-model="reviewForm.treatment_advice" type="textarea" :rows="3" />
        </el-form-item>
        <el-form-item label="预防措施">
          <el-input v-model="reviewForm.prevention_advice" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="审核备注">
          <el-input v-model="reviewForm.expert_notes" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="生成案例">
          <el-switch v-model="reviewForm.create_case" />
          <el-input v-if="reviewForm.create_case" v-model="reviewForm.public_question" placeholder="脱敏后的公开问题"/>
          <el-checkbox v-if="reviewForm.create_case" v-model="reviewForm.publication_confirmed">已确认公开授权及内容脱敏（不公开原始图片和症状）</el-checkbox>
          <span style="margin-left: 8px; color: #999; font-size: 12px;">审核通过后沉淀为案例库条目</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showReviewDialog = false">取消</el-button>
        <el-button type="primary" :loading="reviewSubmitting" @click="submitReview">提交审核</el-button>
      </template>
    </el-dialog>

    <!-- 知识来源弹窗 -->
    <el-dialog v-model="showSourceDialog" :title="editingSource ? '编辑知识来源' : '新增知识来源'" width="520px">
      <el-form :model="sourceForm" label-width="90px">
        <el-form-item label="名称" required>
          <el-input v-model="sourceForm.name" placeholder="如：农业农村部种植业管理司" />
        </el-form-item>
        <el-form-item label="发布机构">
          <el-input v-model="sourceForm.publisher" />
        </el-form-item>
        <el-form-item label="链接">
          <el-input v-model="sourceForm.url" />
        </el-form-item>
        <el-form-item label="可信度">
          <el-rate v-model="sourceForm.reliability" />
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="sourceForm.description" type="textarea" :rows="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showSourceDialog = false">取消</el-button>
        <el-button type="primary" :loading="sourceSubmitting" @click="submitSource">保存</el-button>
      </template>
    </el-dialog>
    </div>
  </div>
</template>

<script setup lang="ts">
import { newPasswordError } from '@/utils/password'
import { ref, reactive, onMounted } from 'vue'
import { authApi, knowledgeApi, adminApi, caseApi, feedbackApi } from '@/api'
import { ElMessage, ElMessageBox } from 'element-plus'
import DOMPurify from 'dompurify'
import { useAuthStore } from '@/stores/auth'
import {
  Search, Plus, Edit, Delete, Lock, View, Refresh,
  User, Reading, Check, DataBoard,
  MagicStick, Cloudy, Cpu, DataAnalysis
} from '@element-plus/icons-vue'
import AppTopbar from '@/components/AppTopbar.vue'
import StatsCharts from '@/components/StatsCharts.vue'

const authStore = useAuthStore()
const activeTab = ref('users')

// 系统监控统计
const rawSystemStats = ref<Record<string, any>>({})
const feedbackStats = ref<Record<string, any>>({})

// 用户管理
const usersLoading = ref(false)
const users = ref<any[]>([])
const usersTotal = ref(0)
const userPage = ref(1)
const pageSize = 20
const userFilters = reactive({ keyword: '', role: '' })
const showInvitationDialog = ref(false)
const invitationForm = reactive({ username: '', email: '' })
const issuedInvitation = ref('')
const issuingInvitation = ref(false)
const issueInvitation = async () => {
  if (!invitationForm.username.trim()) return ElMessage.warning('请填写用户名')
  issuedInvitation.value = ''
  issuingInvitation.value = true
  try {
    const result = await authApi.issueInvitation({ username: invitationForm.username, email: invitationForm.email || undefined })
    issuedInvitation.value = result.invitation_code
    ElMessage.success('邀请码已签发，请妥善转交')
  } catch { /* API interceptor displays the error. */ } finally { issuingInvitation.value = false }
}

const showCreateUserDialog = ref(false)
const editingUser = ref<any>(null)
const submittingUser = ref(false)
const userForm = reactive({ id: '', username: '', email: '', password: '', role: 'user', region: '' })
const userFormRef = ref<any>(null)

const showResetPwdDialog = ref(false)
const resettingPwd = ref(false)
const resetPwdUserId = ref('')
const resetPwdForm = reactive({ password: '', confirmPassword: '' })
const resetPwdFormRef = ref<any>(null)

// 知识审核
const knowledgeLoading = ref(false)
const knowledgeList = ref<any[]>([])
const knowledgeTotal = ref(0)
const knowledgePage = ref(1)
const knowledgeFilters = reactive({ status: '', category: '' })
const categories = ref<{ categories: string[]; crops: string[]; pest_diseases: string[] }>({ categories: [], crops: [], pest_diseases: [] })
const showKnowledgeDetailDialog = ref(false)
const detailKnowledge = ref<any>(null)

// 系统监控
const logsLoading = ref(false)
const systemLogs = ref<any[]>([])
const aiServices = ref<any[]>([])
const systemStats = ref<any[]>([])

// 反馈管理
const feedbackLoading = ref(false)
const feedbackList = ref<any[]>([])
const showFeedbackDialog = ref(false)
const feedbackSubmitting = ref(false)
const activeFeedback = ref<any>(null)
const feedbackForm = reactive({ status: 'submitted', reply: '' })

// 专家审核
const expertLoading = ref(false)
const pendingDiagnoses = ref<any[]>([])
const showReviewDialog = ref(false)
const reviewingCase = ref<any>(null)
const reviewSubmitting = ref(false)
const reviewForm = reactive({ final_diagnosis: '', treatment_advice: '', prevention_advice: '', expert_notes: '', create_case: false, public_question: '', publication_confirmed: false })

// 知识来源
const sourcesLoading = ref(false)
const sources = ref<any[]>([])
const showSourceDialog = ref(false)
const editingSource = ref<any>(null)
const sourceSubmitting = ref(false)
const sourceForm = reactive({ name: '', url: '', publisher: '', description: '', reliability: 3 })

onMounted(async () => {
  await loadCategories()
  await loadUsers()
  await loadSystemStats()
  await loadAIServiceStatus()
  await loadSystemLogs()
  await loadFeedback()
  await loadPendingDiagnoses()
  await loadSources()
})

const loadCategories = async () => {
  try {
    const res = await knowledgeApi.getCategories()
    categories.value = res
  } catch (error) {
    console.error('加载分类失败:', error)
  }
}

// 用户管理
const loadUsers = async () => {
  usersLoading.value = true
  try {
    const res = await authApi.listUsers({
      keyword: userFilters.keyword || undefined,
      role: userFilters.role || undefined,
      skip: (userPage.value - 1) * pageSize,
      limit: pageSize,
    })
    users.value = res
    usersTotal.value = res.length < pageSize ? (userPage.value - 1) * pageSize + res.length : userPage.value * pageSize + 1
  } catch (error) {
    console.error('加载用户失败:', error)
    ElMessage.error('加载失败')
  } finally {
    usersLoading.value = false
  }
}

const handleUsersPageChange = (p: number) => {
  userPage.value = p
  loadUsers()
}

const editUser = (user: any) => {
  editingUser.value = user
  userForm.id = user.id
  userForm.username = user.username
  userForm.email = user.email || ''
  userForm.role = user.role
  userForm.region = user.region || ''
  userForm.password = ''
  showCreateUserDialog.value = true
}

const deleteUser = async (_id: string, username: string) => {
  try {
    await ElMessageBox.confirm(`确定删除用户 "${username}" 吗？`, '提示', { type: 'warning' })
    await authApi.deleteUser(username)
    ElMessage.success('删除成功')
    loadUsers()
  } catch {}
}

const resetUserPassword = (id: string) => {
  resetPwdUserId.value = id
  resetPwdForm.password = ''
  resetPwdForm.confirmPassword = ''
  showResetPwdDialog.value = true
}

const submitUser = async () => {
  try {
    await userFormRef.value?.validate()
  } catch {
    return
  }

  if (!editingUser.value && newPasswordError(userForm.password)) {
    ElMessage.warning(newPasswordError(userForm.password))
    return
  }
  submittingUser.value = true
  try {
    if (editingUser.value) {
      await authApi.updateUser(userForm.id, { role: userForm.role, region: userForm.region })
      ElMessage.success('更新成功')
    } else {
      const invitation = await authApi.issueInvitation({ username: userForm.username, email: userForm.email || undefined })
      const created = await authApi.register({ username: userForm.username, password: userForm.password, email: userForm.email || undefined, invitation_code: invitation.invitation_code })
      await authApi.updateUser(created.id, { role: userForm.role, region: userForm.region })
      ElMessage.success('创建成功')
    }
    showCreateUserDialog.value = false
    resetUserForm()
    loadUsers()
  } catch {
    ElMessage.error('操作失败')
  } finally {
    submittingUser.value = false
  }
}

const resetUserForm = () => {
  editingUser.value = null
  userForm.id = ''
  userForm.username = ''
  userForm.email = ''
  userForm.password = ''
  userForm.role = 'user'
  userForm.region = ''
  userFormRef.value?.resetFields()
}

const confirmResetPwd = async () => {
  try {
    await resetPwdFormRef.value?.validate()
  } catch {
    return
  }
  if (resetPwdForm.password !== resetPwdForm.confirmPassword) {
    ElMessage.error('两次密码不一致')
    return
  }
  if (newPasswordError(resetPwdForm.password)) {
    ElMessage.warning(newPasswordError(resetPwdForm.password))
    return
  }
  resettingPwd.value = true
  try {
    await authApi.resetUserPassword(resetPwdUserId.value, resetPwdForm.password)
    ElMessage.success('密码重置成功')
    showResetPwdDialog.value = false
  } catch {
    ElMessage.error('重置失败')
  } finally {
    resettingPwd.value = false
  }
}

// 知识审核
const loadKnowledgeForReview = async () => {
  knowledgeLoading.value = true
  try {
    const res = await knowledgeApi.list({ 
      status: knowledgeFilters.status, 
      category: knowledgeFilters.category,
      skip: (knowledgePage.value - 1) * pageSize,
      limit: pageSize,
    })
    knowledgeList.value = res
    knowledgeTotal.value = res.length < pageSize ? (knowledgePage.value - 1) * pageSize + res.length : knowledgePage.value * pageSize + 1
  } catch (error) {
    console.error('加载知识失败:', error)
    ElMessage.error('加载失败')
  } finally {
    knowledgeLoading.value = false
  }
}

const searchKnowledge = () => {
  // B7-12：筛选/搜索条件变化时先回到第一页，避免沿用旧页码导致空页被误判为「无匹配」。
  knowledgePage.value = 1
  loadKnowledgeForReview()
}

const handleKnowledgePageChange = (p: number) => {
  knowledgePage.value = p
  loadKnowledgeForReview()
}

const viewKnowledgeDetail = (k: any) => {
  detailKnowledge.value = k
  showKnowledgeDetailDialog.value = true
}

const approveKnowledge = async (id: string) => {
  try {
    await knowledgeApi.update(id, { status: 'published', expected_version: knowledgeList.value.find(k => k.id === id)!.version })
    ElMessage.success('已通过审核')
    loadKnowledgeForReview()
  } catch {
    ElMessage.error('操作失败')
  }
}

const rejectKnowledge = async (id: string) => {
  try {
    await knowledgeApi.update(id, { status: 'draft', expected_version: knowledgeList.value.find(k => k.id === id)!.version })
    ElMessage.success('已退回')
    loadKnowledgeForReview()
  } catch {
    ElMessage.error('操作失败')
  }
}

const deleteKnowledge = async (id: string) => {
  try {
    await ElMessageBox.confirm('确定删除该知识吗？', '提示', { type: 'warning' })
    await knowledgeApi.delete(id)
    ElMessage.success('删除成功')
    loadKnowledgeForReview()
  } catch {}
}

// 系统监控
const loadSystemStats = async () => {
  let stats: any = {}
  try {
    stats = await adminApi.stats()
    rawSystemStats.value = stats
  } catch {
    stats = {}
  }
  try {
    const health = await authApi.healthCheck()
    systemStats.value = [
      { label: '数据库', value: !health.database_available ? '数据库连接异常' : health.mysql ? 'MySQL 连接正常' : 'SQLite 模式', icon: DataBoard, iconClass: 'icon-db' },
      { label: '用户总数', value: stats.users ?? '-', icon: User, iconClass: 'icon-user' },
      { label: '知识条目', value: stats.knowledge ?? '-', icon: Reading, iconClass: 'icon-knowledge' },
      { label: '诊断记录', value: stats.diagnosis ?? '-', icon: Check, iconClass: 'icon-health' },
    ]
  } catch {}
}

const loadSystemLogs = async () => {
  logsLoading.value = true
  try {
    systemLogs.value = await adminApi.logs({ limit: 100 })
  } catch {
    systemLogs.value = []
  } finally {
    logsLoading.value = false
  }
}

// 反馈管理
const loadFeedback = async () => {
  feedbackLoading.value = true
  try {
    feedbackList.value = await feedbackApi.listAll()
  } catch {
    feedbackList.value = []
  } finally {
    feedbackLoading.value = false
  }
  try {
    feedbackStats.value = await feedbackApi.stats()
  } catch {
    feedbackStats.value = {}
  }
}

const openFeedback = (row: any) => {
  activeFeedback.value = row
  feedbackForm.status = row.status || 'submitted'
  feedbackForm.reply = row.reply || ''
  showFeedbackDialog.value = true
}

const submitFeedback = async () => {
  if (!activeFeedback.value) return
  feedbackSubmitting.value = true
  try {
    // B7-6：携带打开弹窗时的版本号，多人基于旧页面处理时后端返回 409。
    await feedbackApi.update(activeFeedback.value.id, {
      ...feedbackForm,
      expected_version: activeFeedback.value.version,
    })
    ElMessage.success('反馈处理结果已保存')
    showFeedbackDialog.value = false
    await loadFeedback()
  } catch {
    ElMessage.error('保存失败')
  } finally {
    feedbackSubmitting.value = false
  }
}

// 专家审核
const loadPendingDiagnoses = async () => {
  expertLoading.value = true
  try {
    pendingDiagnoses.value = await caseApi.pending()
  } catch {
    pendingDiagnoses.value = []
  } finally {
    expertLoading.value = false
  }
}

const openReview = (row: any) => {
  reviewingCase.value = row
  reviewForm.final_diagnosis = row.final_diagnosis || ''
  reviewForm.treatment_advice = row.treatment_advice || ''
  reviewForm.prevention_advice = row.prevention_advice || ''
  reviewForm.expert_notes = ''
  reviewForm.create_case = false
  reviewForm.public_question = ''
  reviewForm.publication_confirmed = false
  showReviewDialog.value = true
}

const submitReview = async () => {
  if (!reviewForm.final_diagnosis.trim()) {
    ElMessage.warning('请填写专家诊断结果')
    return
  }
  reviewSubmitting.value = true
  try {
    await caseApi.review(reviewingCase.value.id, { ...reviewForm, expected_version: reviewingCase.value.version })
    ElMessage.success('审核完成')
    showReviewDialog.value = false
    loadPendingDiagnoses()
  } catch {
    ElMessage.error('审核失败')
  } finally {
    reviewSubmitting.value = false
  }
}

// 知识来源
const loadSources = async () => {
  sourcesLoading.value = true
  try {
    sources.value = await adminApi.listSources()
  } catch {
    sources.value = []
  } finally {
    sourcesLoading.value = false
  }
}

const openSourceDialog = (source?: any) => {
  editingSource.value = source || null
  sourceForm.name = source?.name || ''
  sourceForm.url = source?.url || ''
  sourceForm.publisher = source?.publisher || ''
  sourceForm.description = source?.description || ''
  sourceForm.reliability = source?.reliability ?? 3
  showSourceDialog.value = true
}

const submitSource = async () => {
  if (!sourceForm.name.trim()) {
    ElMessage.warning('请填写来源名称')
    return
  }
  sourceSubmitting.value = true
  try {
    if (editingSource.value) {
      await adminApi.updateSource(editingSource.value.id, { ...sourceForm })
    } else {
      await adminApi.createSource({ ...sourceForm })
    }
    ElMessage.success('保存成功')
    showSourceDialog.value = false
    loadSources()
  } catch {
    ElMessage.error('保存失败')
  } finally {
    sourceSubmitting.value = false
  }
}

const removeSource = async (id: string) => {
  try {
    await ElMessageBox.confirm('确定删除该知识来源吗？', '提示', { type: 'warning' })
    await adminApi.deleteSource(id)
    ElMessage.success('已删除')
    loadSources()
  } catch {}
}

const loadAIServiceStatus = async () => {
  try {
    const health = await authApi.healthCheck()
    aiServices.value = [
      { name: 'DeepSeek', status: health.providers.deepseek, icon: MagicStick },
      { name: '阿里通义', status: health.providers.tongyi, icon: Cloudy },
      { name: '智谱GLM', status: health.providers.zhipu, icon: Cpu },
      { name: 'OpenAI', status: health.providers.openai, icon: DataAnalysis },
    ]
  } catch {}
}

const rebuildVectorIndex = async () => {
  try {
    await ElMessageBox.confirm('重建向量索引可能需要几分钟，期间检索功能不可用。确定继续？', '确认', { type: 'warning' })
    const res: any = await knowledgeApi.rebuildIndex()
    // B7-8：区分「保持旧索引（warning）」与「真正重建完成」，不再一律报成功。
    if (res && res.warning) {
      ElMessage.warning(res.warning)
    } else if (res && res.forced === false) {
      ElMessage.warning('未执行重建，已保持现有索引')
    } else {
      ElMessage.success(`索引重建完成（${res?.indexed_count ?? 0} 块）`)
    }
  } catch (e: any) {
    if (e === 'cancel' || e === 'close') return
    ElMessage.error('重建失败')
  }
}

const clearSystemCache = async () => {
  try {
    if ('caches' in window) {
      const keys = await caches.keys()
      await Promise.all(keys.map((key) => caches.delete(key)))
    }
    sessionStorage.clear()
    ElMessage.success('前端缓存已清理，请刷新页面')
  } catch {
    ElMessage.error('缓存清理失败')
  }
}

const restartServices = () => {
  ElMessage.warning('重启服务需要服务器权限，请在服务器上操作')
}

// 工具函数
const formatDateTime = (dateStr: string) => {
  return new Date(dateStr).toLocaleString('zh-CN')
}

const getRoleType = (role: string) => {
  const types: Record<string, any> = { admin: 'danger', expert: 'warning', user: 'success' }
  return types[role] || 'info'
}

const getRoleLabel = (role: string) => {
  const labels: Record<string, string> = { admin: '管理员', expert: '专家', user: '用户' }
  return labels[role] || role
}

const getCategoryType = (cat: string) => {
  const types: Record<string, any> = { disease: 'danger', pest: 'warning', crop: 'success', treatment: 'primary', prevention: 'info' }
  return types[cat] || 'info'
}

const getStatusType = (status: string) => {
  const types: Record<string, any> = { published: 'success', draft: 'warning', archived: 'info' }
  return types[status] || 'info'
}

const getStatusLabel = (status: string) => {
  const labels: Record<string, string> = { published: '已发布', draft: '草稿/待审核', archived: '已归档' }
  return labels[status] || status
}

const getLogLevelType = (level: string) => {
  const types: Record<string, any> = { error: 'danger', warning: 'warning', info: 'info' }
  return types[level] || 'info'
}

const formatContent = (content: string) => {
  // B7-1：先净化再套用加粗/段落格式。管理员详情正文由专家写入，
  // 未净化直接 v-html 会在管理员上下文执行脚本；此处统一走 DOMPurify。
  const safe = DOMPurify.sanitize(content || '', { USE_PROFILES: { html: true } })
  return safe
    .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
    .replace(/\n\n/g, '</p><p>')
    .replace(/\n/g, '<br>')
    .replace(/^(.*)$/, '<p>$1</p>')
}
</script>

<style scoped>
.admin-page { min-height: 100vh; background: var(--ag-bg); }
.page-body { max-width: 1400px; margin: 0 auto; padding: 24px 20px; }
.page-header { margin-bottom: 22px; }
.page-header h1 { font-size: 22px; color: var(--ag-text); margin: 0 0 6px; display: flex; align-items: center; gap: 8px; }
.page-header p { color: var(--ag-text-2); margin: 0; font-size: 13.5px; }

.admin-tabs :deep(.el-tabs__header) { margin-bottom: 20px; }
.admin-tabs :deep(.el-tabs__nav-wrap) { background: #fff; border-radius: 8px 8px 0 0; }
.admin-tabs :deep(.el-tabs__item) { font-size: 14px; font-weight: 500; }

.card-toolbar { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-bottom: 16px; }

.stat-card { text-align: center; }
.stat-icon { font-size: 32px; width: 64px; height: 64px; border-radius: 50%; display: flex; align-items: center; justify-content: center; margin: 0 auto 12px; }
.icon-db { background: #e0f2fe; color: #0369a1; }
.icon-user { background: var(--ag-primary-bg); color: var(--ag-primary); }
.icon-knowledge { background: #fef3c7; color: #f59e0b; }
.icon-health { background: #fce7f3; color: #ec4899; }
.stat-label { margin: 0; font-size: 13px; color: #999; }
.stat-value { margin: 4px 0 0; font-size: 24px; font-weight: 600; color: #1a1a1a; }

.service-status { display: flex; flex-direction: column; gap: 12px; }
.service-item { display: flex; justify-content: space-between; align-items: center; padding: 12px; background: #f5f7fa; border-radius: 8px; }
.service-info { display: flex; align-items: center; gap: 12px; }
.service-info .el-icon { font-size: 20px; }

.quick-actions { display: flex; flex-direction: column; gap: 12px; }

.knowledge-detail { max-height: 60vh; overflow-y: auto; }
.detail-meta { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 16px; }
.detail-info { margin-bottom: 16px; font-size: 13px; color: #666; }
.detail-info p { margin: 4px 0; }
.detail-content { line-height: 1.8; font-size: 14px; }
.detail-content p { margin: 0 0 12px; }
.detail-content strong { color: var(--ag-primary); }

.readonly-diagnosis { white-space: pre-wrap; color: #666; background: #f7faf8; padding: 10px; border-radius: 6px; width: 100%; }

@media (max-width: 768px) {
  .admin-page { padding: 12px; }
  .page-header h1 { font-size: 20px; }
  .card-toolbar { flex-direction: column; align-items: stretch; }
  .card-toolbar .el-input, .card-toolbar .el-select { width: 100% !important; }
}
</style>

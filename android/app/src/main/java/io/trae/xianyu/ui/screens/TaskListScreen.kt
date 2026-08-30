package io.trae.xianyu.ui.screens

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FloatingActionButton
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import io.trae.xianyu.data.ApiClient
import io.trae.xianyu.data.SessionManager
import io.trae.xianyu.data.TaskDto
import io.trae.xianyu.data.TaskUpdateRequest
import io.trae.xianyu.data.UserDto
import io.trae.xianyu.ui.util.formatPriceRange
import kotlinx.coroutines.launch

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TaskListScreen(
    onCreate: () -> Unit,
    onEdit: (Long) -> Unit,
    onLogout: () -> Unit
) {
    val scope = rememberCoroutineScope()
    var tasks by remember { mutableStateOf<List<TaskDto>>(emptyList()) }
    var me by remember { mutableStateOf<UserDto?>(null) }
    var refreshing by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var deleteTarget by remember { mutableStateOf<TaskDto?>(null) }
    var togglingId by remember { mutableStateOf<Long?>(null) }
    val snackbarHost = remember { SnackbarHostState() }

    suspend fun load() {
        try {
            val token = SessionManager.getToken() ?: throw IllegalStateException("未登录")
            val api = ApiClient.api(SessionManager.getServerUrl())
            if (me == null) me = api.getMe(ApiClient.bearer(token))
            tasks = api.listTasks(ApiClient.bearer(token))
            error = null
        } catch (e: Exception) {
            error = e.message
        }
    }

    LaunchedEffect(Unit) {
        refreshing = true
        load()
        refreshing = false
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("我的监控任务") },
                actions = {
                    me?.username?.let {
                        Text(it, modifier = Modifier.padding(end = 16.dp))
                    }
                    TextButton(onClick = onLogout) { Text("退出") }
                }
            )
        },
        floatingActionButton = {
            FloatingActionButton(onClick = onCreate) {
                Icon(Icons.Filled.Add, contentDescription = "新建")
            }
        },
        snackbarHost = { SnackbarHost(snackbarHost) }
    ) { padding ->
        PullToRefreshBox(
            isRefreshing = refreshing,
            onRefresh = {
                scope.launch {
                    refreshing = true
                    load()
                    refreshing = false
                }
            },
            modifier = Modifier.padding(padding).fillMaxSize()
        ) {
            if (tasks.isEmpty() && !refreshing) {
                Box(Modifier.fillMaxSize().padding(24.dp), contentAlignment = Alignment.Center) {
                    Text(error ?: "暂无任务，点击右下角 + 新建", color = error?.let { MaterialTheme.colorScheme.error } ?: MaterialTheme.colorScheme.onSurfaceVariant)
                }
            } else {
                LazyColumn(
                    modifier = Modifier.fillMaxSize().padding(horizontal = 16.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                    contentPadding = androidx.compose.foundation.layout.PaddingValues(vertical = 16.dp)
                ) {
                    items(tasks, key = { it.id }) { task ->
                        TaskCard(
                            task = task,
                            isAdmin = me?.role == "admin",
                            currentUserId = me?.id,
                            toggling = togglingId == task.id,
                            onToggle = { newValue ->
                                scope.launch {
                                    togglingId = task.id
                                    try {
                                        val token = SessionManager.getToken()!!
                                        val api = ApiClient.api(SessionManager.getServerUrl())
                                        val updated = api.patchTask(
                                            ApiClient.bearer(token), task.id,
                                            TaskUpdateRequest(enabled = newValue)
                                        )
                                        tasks = tasks.map { if (it.id == updated.id) updated else it }
                                    } catch (e: Exception) {
                                        snackbarHost.showSnackbar("切换失败：${e.message}")
                                    } finally {
                                        togglingId = null
                                    }
                                }
                            },
                            onEdit = { onEdit(task.id) },
                            onLongPress = { deleteTarget = task }
                        )
                    }
                }
            }
        }
    }

    deleteTarget?.let { target ->
        AlertDialog(
            onDismissRequest = { deleteTarget = null },
            title = { Text("删除任务") },
            text = { Text("确认删除「${target.keyword}」？") },
            confirmButton = {
                TextButton(onClick = {
                    val t = target
                    deleteTarget = null
                    scope.launch {
                        try {
                            val token = SessionManager.getToken()!!
                            val api = ApiClient.api(SessionManager.getServerUrl())
                            api.deleteTask(ApiClient.bearer(token), t.id)
                            tasks = tasks.filter { it.id != t.id }
                        } catch (e: Exception) {
                            snackbarHost.showSnackbar("删除失败：${e.message}")
                        }
                    }
                }) { Text("删除") }
            },
            dismissButton = { TextButton(onClick = { deleteTarget = null }) { Text("取消") } }
        )
    }
}

@OptIn(ExperimentalFoundationApi::class, ExperimentalLayoutApi::class, ExperimentalMaterial3Api::class)
@Composable
private fun TaskCard(
    task: TaskDto,
    isAdmin: Boolean,
    currentUserId: Long?,
    toggling: Boolean,
    onToggle: (Boolean) -> Unit,
    onEdit: () -> Unit,
    onLongPress: () -> Unit
) {
    ElevatedCard(
        modifier = Modifier
            .fillMaxWidth()
            .combinedClickable(onClick = onEdit, onLongClick = onLongPress)
    ) {
        Column(Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    task.keyword,
                    style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.Bold,
                    modifier = Modifier.weight(1f)
                )
                Switch(
                    checked = task.enabled,
                    onCheckedChange = onToggle,
                    enabled = !toggling
                )
            }
            val priceText = formatPriceRange(task.priceMin, task.priceMax)
            if (priceText.isNotEmpty()) {
                Spacer(Modifier.size(6.dp))
                Text(priceText, color = MaterialTheme.colorScheme.error)
            }
            if (!task.excludeWords.isNullOrEmpty()) {
                Spacer(Modifier.size(8.dp))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    task.excludeWords.forEach { word ->
                        AssistChip(onClick = {}, label = { Text(word) })
                    }
                }
            }
            if (isAdmin && currentUserId != null && task.ownerId != currentUserId) {
                Spacer(Modifier.size(8.dp))
                Text(
                    "owner: ${task.ownerId}",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.secondary
                )
            }
        }
    }
}

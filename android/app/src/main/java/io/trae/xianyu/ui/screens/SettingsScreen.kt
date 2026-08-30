package io.trae.xianyu.ui.screens

import android.content.Intent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import io.trae.xianyu.data.ApiClient
import io.trae.xianyu.data.SessionManager
import io.trae.xianyu.data.UserDto
import io.trae.xianyu.service.WebSocketService
import kotlinx.coroutines.launch

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(
    onAbout: () -> Unit,
    onLogout: () -> Unit
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var me by remember { mutableStateOf<UserDto?>(null) }
    var serverUrl by remember { mutableStateOf("") }
    var monitoring by remember { mutableStateOf(true) }
    var saving by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf<String?>(null) }
    var loggingOut by remember { mutableStateOf(false) }

    LaunchedEffect(Unit) {
        serverUrl = SessionManager.getServerUrl()
        try {
            val token = SessionManager.getToken()
            if (token != null) {
                me = ApiClient.api(SessionManager.getServerUrl()).getMe(ApiClient.bearer(token))
            }
        } catch (_: Exception) {
            // ignore
        }
    }

    Scaffold(
        topBar = { TopAppBar(title = { Text("设置") }) }
    ) { padding ->
        Column(
            modifier = Modifier
                .padding(padding)
                .padding(16.dp)
                .fillMaxWidth()
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(16.dp)
        ) {
            ElevatedCard(modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("当前用户", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                    val u = me
                    if (u == null) {
                        Text("加载中…", color = MaterialTheme.colorScheme.onSurfaceVariant)
                    } else {
                        Text("用户名：${u.username}")
                        Text("角色：${u.role}")
                        u.createdAt?.let { Text("注册时间：$it") }
                        u.taskCount?.let { Text("任务数：$it") }
                    }
                }
            }

            ElevatedCard(modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text("服务器", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                    OutlinedTextField(
                        value = serverUrl,
                        onValueChange = { serverUrl = it },
                        label = { Text("后端 URL") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    Button(
                        onClick = {
                            scope.launch {
                                saving = true
                                SessionManager.setServerUrl(serverUrl.trim())
                                message = "已保存"
                                saving = false
                            }
                        },
                        enabled = !saving,
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        if (saving) {
                            CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                        } else {
                            Text("保存")
                        }
                    }
                }
            }

            ElevatedCard(modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(16.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("监控服务", modifier = Modifier.weight(1f))
                        Switch(
                            checked = monitoring,
                            onCheckedChange = { enabled ->
                                monitoring = enabled
                                if (enabled) {
                                    ContextCompat.startForegroundService(
                                        context, Intent(context, WebSocketService::class.java)
                                    )
                                } else {
                                    context.stopService(Intent(context, WebSocketService::class.java))
                                }
                            }
                        )
                    }
                    Text(
                        if (monitoring) "WebSocket 监听运行中" else "已停止监听",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }

            OutlinedButton(onClick = onAbout, modifier = Modifier.fillMaxWidth()) {
                Text("关于")
            }

            Button(
                onClick = {
                    scope.launch {
                        loggingOut = true
                        try {
                            val token = SessionManager.getToken()
                            if (token != null) {
                                ApiClient.api(SessionManager.getServerUrl())
                                    .logout(ApiClient.bearer(token))
                            }
                        } catch (_: Exception) {
                            // best effort
                        }
                        context.stopService(Intent(context, WebSocketService::class.java))
                        SessionManager.clearSession()
                        loggingOut = false
                        onLogout()
                    }
                },
                enabled = !loggingOut,
                modifier = Modifier.fillMaxWidth(),
                colors = androidx.compose.material3.ButtonDefaults.buttonColors(
                    containerColor = MaterialTheme.colorScheme.error
                )
            ) {
                if (loggingOut) {
                    CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                } else {
                    Text("退出登录")
                }
            }

            message?.let {
                Text(it, color = MaterialTheme.colorScheme.secondary, style = MaterialTheme.typography.bodySmall)
            }
            Spacer(Modifier.size(16.dp))
        }
    }
}

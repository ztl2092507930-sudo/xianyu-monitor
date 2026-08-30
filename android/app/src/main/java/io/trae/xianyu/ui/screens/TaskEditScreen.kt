package io.trae.xianyu.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import io.trae.xianyu.data.ApiClient
import io.trae.xianyu.data.SessionManager
import io.trae.xianyu.data.TaskCreateRequest
import io.trae.xianyu.data.TaskUpdateRequest
import kotlinx.coroutines.launch

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TaskEditScreen(
    taskId: Long,
    onSaved: () -> Unit,
    onCancel: () -> Unit
) {
    val scope = rememberCoroutineScope()
    var keyword by remember { mutableStateOf("") }
    var priceMin by remember { mutableStateOf("") }
    var priceMax by remember { mutableStateOf("") }
    var excludeWords by remember { mutableStateOf("") }
    var enabled by remember { mutableStateOf(true) }
    var loading by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var loaded by remember { mutableStateOf(false) }

    LaunchedEffect(taskId) {
        if (taskId > 0) {
            try {
                val token = SessionManager.getToken()
                if (token != null) {
                    val api = ApiClient.api(SessionManager.getServerUrl())
                    val t = api.listTasks(ApiClient.bearer(token)).first { it.id == taskId }
                    keyword = t.keyword
                    priceMin = t.priceMin?.toString() ?: ""
                    priceMax = t.priceMax?.toString() ?: ""
                    excludeWords = t.excludeWords?.joinToString(", ") ?: ""
                    enabled = t.enabled
                }
            } catch (e: Exception) {
                error = "加载失败：${e.message}"
            }
        }
        loaded = true
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(if (taskId <= 0) "新建任务" else "编辑任务") },
                navigationIcon = {
                    IconButton(onClick = onCancel) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "返回")
                    }
                }
            )
        }
    ) { padding ->
        Column(
            modifier = Modifier
                .padding(padding)
                .padding(16.dp)
                .fillMaxWidth()
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            OutlinedTextField(
                value = keyword,
                onValueChange = { keyword = it },
                label = { Text("关键词 *") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )
            OutlinedTextField(
                value = priceMin,
                onValueChange = { priceMin = it },
                label = { Text("最低价") },
                singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                modifier = Modifier.fillMaxWidth()
            )
            OutlinedTextField(
                value = priceMax,
                onValueChange = { priceMax = it },
                label = { Text("最高价") },
                singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                modifier = Modifier.fillMaxWidth()
            )
            OutlinedTextField(
                value = excludeWords,
                onValueChange = { excludeWords = it },
                label = { Text("排除词（逗号分隔）") },
                modifier = Modifier.fillMaxWidth()
            )
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("启用任务", modifier = Modifier.weight(1f))
                Switch(checked = enabled, onCheckedChange = { enabled = it })
            }
            error?.let {
                Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
            }
            Button(
                onClick = {
                    scope.launch {
                        loading = true
                        error = null
                        try {
                            val token = SessionManager.getToken() ?: throw IllegalStateException("未登录")
                            val api = ApiClient.api(SessionManager.getServerUrl())
                            val min = priceMin.trim().toDoubleOrNull()
                            val max = priceMax.trim().toDoubleOrNull()
                            val ex = excludeWords
                                .split(",", "，")
                                .map { it.trim() }
                                .filter { it.isNotEmpty() }
                                .let { if (it.isEmpty()) null else it }
                            if (taskId <= 0) {
                                api.createTask(
                                    ApiClient.bearer(token),
                                    TaskCreateRequest(keyword.trim(), min, max, ex, enabled)
                                )
                            } else {
                                api.patchTask(
                                    ApiClient.bearer(token), taskId,
                                    TaskUpdateRequest(keyword.trim(), min, max, ex, enabled)
                                )
                            }
                            onSaved()
                        } catch (e: Exception) {
                            error = e.message ?: "保存失败"
                        } finally {
                            loading = false
                        }
                    }
                },
                enabled = !loading && keyword.isNotBlank() && loaded,
                modifier = Modifier.fillMaxWidth()
            ) {
                if (loading) {
                    CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                } else {
                    Text("保存")
                }
            }
        }
    }
}

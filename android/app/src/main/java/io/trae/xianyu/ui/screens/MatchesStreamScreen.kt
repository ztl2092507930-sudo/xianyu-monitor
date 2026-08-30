package io.trae.xianyu.ui.screens

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import coil.compose.AsyncImage
import io.trae.xianyu.data.ApiClient
import io.trae.xianyu.data.MatchDto
import io.trae.xianyu.data.MatchEvent
import io.trae.xianyu.data.SessionManager
import io.trae.xianyu.service.MatchBus
import io.trae.xianyu.service.WebSocketService
import io.trae.xianyu.service.WsState
import io.trae.xianyu.ui.util.relativeTime
import androidx.compose.runtime.collectAsState

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MatchesStreamScreen() {
    val context = LocalContext.current
    val wsState by MatchBus.state.collectAsState()
    val lastEventId by MatchBus.lastEventId.collectAsState()
    var matches by remember { mutableStateOf<List<MatchEvent>>(emptyList()) }
    var loading by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    DisposableEffect(Unit) {
        ContextCompat.startForegroundService(
            context, Intent(context, WebSocketService::class.java)
        )
        onDispose {
            context.stopService(Intent(context, WebSocketService::class.java))
        }
    }

    LaunchedEffect(Unit) {
        MatchBus.events.collect { e ->
            matches = (listOf(e) + matches).take(500)
        }
    }

    LaunchedEffect(Unit) {
        loading = true
        try {
            val token = SessionManager.getToken()
            if (token != null) {
                val api = ApiClient.api(SessionManager.getServerUrl())
                val list = api.listMatches(ApiClient.bearer(token), limit = 100)
                val events = list.map { it.toEvent() }
                matches = (events + matches).distinctBy { it.eventId }.take(500)
            }
        } catch (e: Exception) {
            error = e.message
        } finally {
            loading = false
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(title = { Text("实时匹配") })
        }
    ) { padding ->
        Column(Modifier.padding(padding).fillMaxSize()) {
            ConnectionStatusBar(wsState, lastEventId)
            if (loading) {
                LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
            }
            error?.let {
                Text(
                    it,
                    color = MaterialTheme.colorScheme.error,
                    modifier = Modifier.padding(16.dp)
                )
            }
            if (matches.isEmpty() && !loading) {
                Box(Modifier.fillMaxSize().padding(24.dp), contentAlignment = Alignment.Center) {
                    Text("暂无匹配，等待上新…", color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            } else {
                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    items(matches, key = { it.eventId }) { e ->
                        MatchCard(e) { openUrl(context, e.url) }
                    }
                }
            }
        }
    }
}

@Composable
private fun ConnectionStatusBar(state: WsState, lastEventId: Long) {
    val (text, color) = when (state) {
        WsState.CONNECTED -> "已连接" to Color(0xFF16A34A)
        WsState.CONNECTING -> "连接中…" to MaterialTheme.colorScheme.secondary
        WsState.FAILED -> "已断开（重连中）" to MaterialTheme.colorScheme.error
        WsState.DISCONNECTED -> "未连接" to MaterialTheme.colorScheme.error
    }
    Surface(
        tonalElevation = 1.dp,
        modifier = Modifier.fillMaxWidth()
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 16.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Box(
                modifier = Modifier
                    .size(10.dp)
                    .clip(RoundedCornerShape(50))
                    .background(color)
            )
            Spacer(Modifier.size(8.dp))
            Text(text, style = MaterialTheme.typography.bodyMedium)
            Spacer(Modifier.weight(1f))
            if (lastEventId > 0) {
                Text(
                    "last: #$lastEventId",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
        }
    }
}

@Composable
private fun MatchCard(e: MatchEvent, onClickTitle: () -> Unit) {
    Card(modifier = Modifier.fillMaxWidth()) {
        Row(modifier = Modifier.padding(12.dp)) {
            val image = e.image
            if (!image.isNullOrBlank()) {
                AsyncImage(
                    model = image,
                    contentDescription = e.title,
                    contentScale = ContentScale.Crop,
                    modifier = Modifier
                        .size(72.dp)
                        .clip(RoundedCornerShape(8.dp))
                )
                Spacer(Modifier.size(12.dp))
            }
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    e.title,
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 2,
                    color = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.clickable(onClick = onClickTitle)
                )
                Spacer(Modifier.size(4.dp))
                e.price?.let {
                    Text("¥$it", color = MaterialTheme.colorScheme.error, fontWeight = FontWeight.Bold)
                }
                Spacer(Modifier.size(4.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(50))
                            .background(MaterialTheme.colorScheme.secondaryContainer)
                            .padding(horizontal = 8.dp, vertical = 2.dp)
                    ) {
                        Text(
                            "任务#${e.taskId}",
                            style = MaterialTheme.typography.labelSmall
                        )
                    }
                    Text(
                        e.ownerUsername,
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                Spacer(Modifier.size(4.dp))
                Text(
                    relativeTime(e.createdAt),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
        }
    }
}

private fun openUrl(context: android.content.Context, url: String) {
    try {
        context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
    } catch (_: Exception) {
        // no browser available
    }
}

private fun MatchDto.toEvent(): MatchEvent = MatchEvent(
    eventId = eventId,
    ownerId = ownerId,
    ownerUsername = ownerUsername,
    taskId = taskId,
    itemId = itemId,
    title = title,
    price = price,
    url = url,
    image = image,
    createdAt = createdAt
)

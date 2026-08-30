package io.trae.xianyu.service

import android.app.Service
import android.content.Intent
import android.os.IBinder
import io.trae.xianyu.data.HelloEvent
import io.trae.xianyu.data.MatchEvent
import io.trae.xianyu.data.SessionManager
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import java.net.URLEncoder
import java.util.concurrent.TimeUnit

enum class WsState { DISCONNECTED, CONNECTING, CONNECTED, FAILED }

object MatchBus {
    private val _events = MutableSharedFlow<MatchEvent>(extraBufferCapacity = 64)
    val events: SharedFlow<MatchEvent> = _events.asSharedFlow()

    private val _hello = MutableSharedFlow<HelloEvent>(extraBufferCapacity = 4)
    val hello: SharedFlow<HelloEvent> = _hello.asSharedFlow()

    private val _state = MutableStateFlow(WsState.DISCONNECTED)
    val state: StateFlow<WsState> = _state.asStateFlow()

    private val _lastEventId = MutableStateFlow(0L)
    val lastEventId: StateFlow<Long> = _lastEventId.asStateFlow()

    fun emitMatch(e: MatchEvent) {
        _events.tryEmit(e)
        _lastEventId.value = e.eventId
    }

    fun emitHello(e: HelloEvent) { _hello.tryEmit(e) }
    fun setState(s: WsState) { _state.value = s }
}

class WebSocketService : Service() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val json = Json { ignoreUnknownKeys = true; isLenient = true }

    private var client: OkHttpClient? = null
    private var webSocket: WebSocket? = null
    private var reconnectJob: Job? = null
    private var attempt = 0

    @Volatile private var stopped = false
    @Volatile private var shouldReconnect = false

    override fun onCreate() {
        super.onCreate()
        NotificationHelper.init(this)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        NotificationHelper.startForeground(this, this)
        stopped = false
        shouldReconnect = true
        startConnection()
        return START_STICKY
    }

    private fun startConnection() {
        scope.launch {
            val token = SessionManager.getToken()
            if (token.isNullOrBlank()) {
                stopSelf()
                return@launch
            }
            val serverUrl = SessionManager.getServerUrl()
            connect(buildWsUrl(serverUrl, token))
        }
    }

    private fun connect(url: String) {
        if (stopped || !shouldReconnect) return
        MatchBus.setState(WsState.CONNECTING)
        val c = client ?: OkHttpClient.Builder()
            .pingInterval(20, TimeUnit.SECONDS)
            .build()
            .also { client = it }
        webSocket?.cancel()
        val req = Request.Builder().url(url).build()
        webSocket = c.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                attempt = 0
                MatchBus.setState(WsState.CONNECTED)
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                handleMessage(text)
            }

            override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                handleMessage(bytes.utf8())
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                MatchBus.setState(WsState.DISCONNECTED)
                scheduleReconnect()
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                MatchBus.setState(WsState.FAILED)
                scheduleReconnect()
            }
        })
    }

    private fun scheduleReconnect() {
        if (stopped || !shouldReconnect) return
        attempt = (attempt + 1).coerceAtMost(5)
        val backoff = when (attempt) {
            1 -> 1000L
            2 -> 2000L
            3 -> 4000L
            4 -> 8000L
            else -> 15000L
        }
        reconnectJob?.cancel()
        reconnectJob = scope.launch {
            delay(backoff)
            val token = SessionManager.getToken()
            if (token.isNullOrBlank()) {
                stopSelf()
                return@launch
            }
            connect(buildWsUrl(SessionManager.getServerUrl(), token))
        }
    }

    private fun handleMessage(text: String) {
        try {
            val element = json.parseToJsonElement(text)
            val type = element.jsonObject["type"]?.jsonPrimitive?.content
            when (type) {
                "hello" -> {
                    val e = json.decodeFromString<HelloEvent>(text)
                    MatchBus.emitHello(e)
                }
                "match" -> {
                    val e = json.decodeFromString<MatchEvent>(text)
                    MatchBus.emitMatch(e)
                    if (NotificationHelper.hasNotificationPermission(this)) {
                        NotificationHelper.notifyMatch(this, e.eventId, e.title, e.price, e.url)
                    }
                }
            }
        } catch (_: Exception) {
            // ignore malformed frames
        }
    }

    private fun buildWsUrl(serverUrl: String, token: String): String {
        val base = if (serverUrl.endsWith("/")) serverUrl.dropLast(1) else serverUrl
        val wsBase = when {
            base.startsWith("https://", ignoreCase = true) -> "wss://" + base.substring(8)
            base.startsWith("http://", ignoreCase = true) -> "ws://" + base.substring(7)
            else -> base
        }
        val encoded = URLEncoder.encode(token, "UTF-8")
        return "$wsBase/ws?token=$encoded"
    }

    override fun onDestroy() {
        stopped = true
        shouldReconnect = false
        reconnectJob?.cancel()
        webSocket?.close(1000, "bye")
        client?.dispatcher?.executorService?.shutdown()
        MatchBus.setState(WsState.DISCONNECTED)
        scope.cancel()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}

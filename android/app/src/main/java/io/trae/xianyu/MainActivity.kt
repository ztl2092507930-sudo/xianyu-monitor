package io.trae.xianyu

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Surface
import androidx.compose.ui.Modifier
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import io.trae.xianyu.data.SessionManager
import io.trae.xianyu.service.NotificationHelper
import io.trae.xianyu.service.WebSocketService
import io.trae.xianyu.ui.nav.AppNavHost
import io.trae.xianyu.ui.theme.XianyuTheme
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        SessionManager.init(applicationContext)
        NotificationHelper.init(this)
        setContent {
            XianyuTheme {
                Surface(modifier = Modifier.fillMaxSize()) {
                    AppNavHost()
                }
            }
        }

        lifecycleScope.launch {
            val token = SessionManager.getToken()
            if (!token.isNullOrBlank()) {
                ContextCompat.startForegroundService(
                    this@MainActivity,
                    Intent(this@MainActivity, WebSocketService::class.java)
                )
            }
        }
    }
}

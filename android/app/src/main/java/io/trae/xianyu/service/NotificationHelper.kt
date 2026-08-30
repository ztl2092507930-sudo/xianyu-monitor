package io.trae.xianyu.service

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import io.trae.xianyu.MainActivity

object NotificationHelper {

    const val CHANNEL_MATCHES = "xianyu_matches"
    const val CHANNEL_SERVICE = "xianyu_service"
    const val NOTIF_SERVICE_ID = 1001
    const val NOTIF_MATCH_BASE = 2000

    fun init(context: Context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val nm = context.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL_MATCHES, "匹配提醒", NotificationManager.IMPORTANCE_HIGH)
        )
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL_SERVICE, "监控服务", NotificationManager.IMPORTANCE_LOW)
        )
    }

    fun hasNotificationPermission(context: Context): Boolean {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            ContextCompat.checkSelfPermission(
                context, Manifest.permission.POST_NOTIFICATIONS
            ) == PackageManager.PERMISSION_GRANTED
        } else true
    }

    fun buildServiceNotification(context: Context): Notification {
        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val pi = PendingIntent.getActivity(
            context, 0, intent,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        return NotificationCompat.Builder(context, CHANNEL_SERVICE)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("闲鱼监控运行中")
            .setContentText("正在监听上新匹配…")
            .setOngoing(true)
            .setContentIntent(pi)
            .build()
    }

    fun buildMatchNotification(context: Context, title: String, price: String?, url: String): Notification {
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK
        }
        val pi = PendingIntent.getActivity(
            context, url.hashCode(), intent,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val text = if (price.isNullOrEmpty()) title else "$title  ¥$price"
        return NotificationCompat.Builder(context, CHANNEL_MATCHES)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("发现新匹配")
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setAutoCancel(true)
            .setContentIntent(pi)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .build()
    }

    fun startForeground(service: Service, context: Context) {
        val notification = buildServiceNotification(context)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            service.startForeground(
                NOTIF_SERVICE_ID, notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
            )
        } else {
            service.startForeground(NOTIF_SERVICE_ID, notification)
        }
    }

    fun notifyMatch(context: Context, id: Long, title: String, price: String?, url: String) {
        if (!hasNotificationPermission(context)) return
        val nm = context.getSystemService(NotificationManager::class.java)
        nm.notify(NOTIF_MATCH_BASE + (id % 10000L).toInt(), buildMatchNotification(context, title, price, url))
    }
}

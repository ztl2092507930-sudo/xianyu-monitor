package io.trae.xianyu.data

import android.content.Context
import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map

private val Context.dataStore: DataStore<Preferences> by preferencesDataStore(name = "xianyu_session")

object SessionManager {

    // 模拟器默认指向宿主机；真机需在登录页手输局域网/公网地址
    private const val DEFAULT_SERVER_URL = "http://10.0.2.2:8000"

    private val KEY_TOKEN = stringPreferencesKey("token")
    private val KEY_USERNAME = stringPreferencesKey("username")
    private val KEY_ROLE = stringPreferencesKey("role")
    private val KEY_SERVER_URL = stringPreferencesKey("server_url")

    private lateinit var appContext: Context

    fun init(context: Context) {
        appContext = context.applicationContext
    }

    private fun store(): DataStore<Preferences> = appContext.dataStore

    val tokenFlow: Flow<String?> by lazy { store().data.map { it[KEY_TOKEN] } }
    val usernameFlow: Flow<String?> by lazy { store().data.map { it[KEY_USERNAME] } }
    val roleFlow: Flow<String?> by lazy { store().data.map { it[KEY_ROLE] } }
    val serverUrlFlow: Flow<String> by lazy { store().data.map { it[KEY_SERVER_URL] ?: DEFAULT_SERVER_URL } }

    suspend fun saveSession(token: String, username: String, role: String) {
        store().edit { it[KEY_TOKEN] = token; it[KEY_USERNAME] = username; it[KEY_ROLE] = role }
    }

    suspend fun setServerUrl(url: String) {
        store().edit { it[KEY_SERVER_URL] = url }
    }

    suspend fun clearSession() {
        store().edit { it.remove(KEY_TOKEN); it.remove(KEY_USERNAME); it.remove(KEY_ROLE) }
    }

    suspend fun getToken(): String? = tokenFlow.first()
    suspend fun getUsername(): String? = usernameFlow.first()
    suspend fun getRole(): String? = roleFlow.first()
    suspend fun getServerUrl(): String = serverUrlFlow.first()
}

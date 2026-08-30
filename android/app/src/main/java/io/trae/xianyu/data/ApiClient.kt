package io.trae.xianyu.data

import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.logging.HttpLoggingInterceptor
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.Header
import retrofit2.http.PATCH
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query
import java.util.concurrent.TimeUnit

object ApiClient {

    private val json = Json {
        ignoreUnknownKeys = true
        isLenient = true
        encodeDefaults = true
        explicitNulls = false
    }

    private fun okHttp(): OkHttpClient {
        val logger = HttpLoggingInterceptor().apply {
            // release 包降级为 BASIC，避免把请求体（含登录密码）全量打进日志
            level = if (io.trae.xianyu.BuildConfig.DEBUG) {
                HttpLoggingInterceptor.Level.BODY
            } else {
                HttpLoggingInterceptor.Level.BASIC
            }
        }
        return OkHttpClient.Builder()
            .addInterceptor(logger)
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(30, TimeUnit.SECONDS)
            .writeTimeout(30, TimeUnit.SECONDS)
            .pingInterval(30, TimeUnit.SECONDS)
            .build()
    }

    suspend fun getClient(serverUrl: String): Retrofit {
        val baseUrl = if (serverUrl.endsWith("/")) serverUrl else "$serverUrl/"
        return Retrofit.Builder()
            .baseUrl(baseUrl)
            .client(okHttp())
            .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
            .build()
    }

    suspend fun api(serverUrl: String): ApiService = getClient(serverUrl).create(ApiService::class.java)

    fun bearer(token: String): String = "Bearer $token"
}

interface ApiService {
    @POST("login")
    suspend fun login(@Body req: LoginRequest): LoginResponse

    @POST("logout")
    suspend fun logout(@Header("Authorization") auth: String): retrofit2.Response<Unit>

    @GET("me")
    suspend fun getMe(@Header("Authorization") auth: String): UserDto

    @GET("tasks")
    suspend fun listTasks(
        @Header("Authorization") auth: String,
        @Query("owner_id") ownerId: Long? = null
    ): List<TaskDto>

    @POST("tasks")
    suspend fun createTask(
        @Header("Authorization") auth: String,
        @Body req: TaskCreateRequest
    ): TaskDto

    @PATCH("tasks/{id}")
    suspend fun patchTask(
        @Header("Authorization") auth: String,
        @Path("id") id: Long,
        @Body req: TaskUpdateRequest
    ): TaskDto

    @DELETE("tasks/{id}")
    suspend fun deleteTask(
        @Header("Authorization") auth: String,
        @Path("id") id: Long
    ): retrofit2.Response<Unit>

    @GET("matches")
    suspend fun listMatches(
        @Header("Authorization") auth: String,
        @Query("since") since: Long? = null,
        @Query("limit") limit: Int? = null,
        @Query("owner_id") ownerId: Long? = null
    ): List<MatchDto>

    @GET("health")
    suspend fun health(): HealthDto
}

package io.trae.xianyu.data

import kotlinx.serialization.Serializable
import kotlinx.serialization.SerialName

@Serializable
data class LoginRequest(val username: String)

@Serializable
data class LoginResponse(
    val token: String,
    val username: String,
    val role: String,
    @SerialName("expires_in") val expiresIn: Long? = null,
    val redirect: String? = null
)

@Serializable
data class UserDto(
    val id: Long,
    val username: String,
    val role: String,
    @SerialName("created_at") val createdAt: String? = null,
    @SerialName("task_count") val taskCount: Long? = null
)

@Serializable
data class TaskDto(
    val id: Long,
    @SerialName("owner_id") val ownerId: Long,
    val keyword: String,
    @SerialName("price_min") val priceMin: Double? = null,
    @SerialName("price_max") val priceMax: Double? = null,
    @SerialName("exclude_words") val excludeWords: List<String>? = null,
    val enabled: Boolean,
    @SerialName("created_at") val createdAt: String? = null,
    @SerialName("updated_at") val updatedAt: String? = null
)

@Serializable
data class TaskCreateRequest(
    val keyword: String,
    @SerialName("price_min") val priceMin: Double? = null,
    @SerialName("price_max") val priceMax: Double? = null,
    @SerialName("exclude_words") val excludeWords: List<String>? = null,
    val enabled: Boolean = true
)

@Serializable
data class TaskUpdateRequest(
    val keyword: String? = null,
    @SerialName("price_min") val priceMin: Double? = null,
    @SerialName("price_max") val priceMax: Double? = null,
    @SerialName("exclude_words") val excludeWords: List<String>? = null,
    val enabled: Boolean? = null
)

@Serializable
data class MatchDto(
    @SerialName("event_id") val eventId: Long,
    @SerialName("owner_id") val ownerId: Long,
    @SerialName("owner_username") val ownerUsername: String,
    @SerialName("task_id") val taskId: Long,
    @SerialName("item_id") val itemId: String,
    val title: String,
    val price: String? = null,
    val url: String,
    val image: String? = null,
    @SerialName("created_at") val createdAt: String
)

@Serializable
data class HelloUser(
    val id: Long,
    val username: String,
    val role: String
)

@Serializable
data class HelloEvent(
    val type: String = "hello",
    val user: HelloUser,
    val ts: Long
)

@Serializable
data class MatchEvent(
    val type: String = "match",
    @SerialName("event_id") val eventId: Long,
    @SerialName("owner_id") val ownerId: Long,
    @SerialName("owner_username") val ownerUsername: String,
    @SerialName("task_id") val taskId: Long,
    @SerialName("item_id") val itemId: String,
    val title: String,
    val price: String? = null,
    val url: String,
    val image: String? = null,
    @SerialName("created_at") val createdAt: String
)

@Serializable
data class HealthDto(
    val status: String,
    val version: String? = null
)

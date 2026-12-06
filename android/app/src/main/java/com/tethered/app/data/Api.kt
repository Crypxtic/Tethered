package com.tethered.app.data

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNamingStrategy
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.serializer
import okhttp3.Cookie
import okhttp3.CookieJar
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException
import java.util.concurrent.TimeUnit

/** An error the Tethered server sent back (FastAPI `{"detail": ...}`), or a transport failure (status 0). */
class ApiException(val status: Int, override val message: String) : Exception(message) {
    val isUnauthorized get() = status == 401
}

/**
 * The server's JSON is snake_case; Kotlin properties are camelCase. Map keys (e.g. baseline
 * metrics "sleep_min") are left as they are.
 */
@OptIn(ExperimentalSerializationApi::class)
val TetheredJson = Json {
    ignoreUnknownKeys = true
    explicitNulls = false
    coerceInputValues = true
    namingStrategy = JsonNamingStrategy.SnakeCase
    encodeDefaults = true
}

/**
 * Talks to the Tethered (CareCircle) server's routes. Auth is the server's HttpOnly session
 * cookie, kept by [PersistentCookieJar] so it survives app restarts until the server expires it.
 */
class Api(private val cookies: PersistentCookieJar, baseUrl: String) {
    @Volatile var baseUrl: HttpUrl = baseUrl.toHttpUrlOrNull() ?: "http://10.0.2.2:8000".toHttpUrlOrNull()!!
        private set

    val client: OkHttpClient = OkHttpClient.Builder()
        .cookieJar(cookies)
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .build()

    fun setBaseUrl(url: HttpUrl) { baseUrl = url }

    fun clearCookies() = cookies.clear()

    suspend inline fun <reified T> get(path: String, query: Map<String, String> = emptyMap()): T =
        decode(call("GET", path, query, null))

    suspend inline fun <reified T> post(path: String): T = decode(call("POST", path, emptyMap(), "{}"))

    suspend inline fun <reified B, reified T> post(path: String, body: B): T =
        decode(call("POST", path, emptyMap(), TetheredJson.encodeToString(serializer<B>(), body)))

    suspend inline fun <reified B, reified T> put(path: String, body: B): T =
        decode(call("PUT", path, emptyMap(), TetheredJson.encodeToString(serializer<B>(), body)))

    suspend inline fun <reified T> delete(path: String): T = decode(call("DELETE", path, emptyMap(), null))

    inline fun <reified T> decode(text: String): T = try {
        TetheredJson.decodeFromString(serializer<T>(), text.ifBlank { "{}" })
    } catch (e: Exception) {
        throw ApiException(200, "The server sent something this app version doesn't understand.")
    }

    suspend fun call(method: String, path: String, query: Map<String, String>, json: String?): String =
        withContext(Dispatchers.IO) {
            val url = baseUrl.newBuilder().apply {
                path.trimStart('/').split('/').forEach { addPathSegment(it) }
                query.forEach { (k, v) -> addQueryParameter(k, v) }
            }.build()
            val body = json?.toRequestBody(JSON_TYPE)
            val request = Request.Builder().url(url).header("Accept", "application/json")
                .method(method, body ?: if (method == "POST" || method == "PUT") "{}".toRequestBody(JSON_TYPE) else null)
                .build()
            val response = try {
                client.newCall(request).execute()
            } catch (e: IOException) {
                throw ApiException(0, "Couldn't reach the Tethered server at ${baseUrl.host}:${baseUrl.port}.")
            }
            response.use {
                val text = it.body?.string().orEmpty()
                if (!it.isSuccessful) throw ApiException(it.code, detail(text) ?: "Something went wrong (${it.code}).")
                text
            }
        }

    companion object {
        val JSON_TYPE = "application/json; charset=utf-8".toMediaType()

        /** FastAPI errors: `{"detail": "text"}` or, for validation, `{"detail": [{"msg": ...}]}`. */
        fun detail(text: String): String? = try {
            when (val d = TetheredJson.parseToJsonElement(text).jsonObject["detail"]) {
                is JsonPrimitive -> d.contentOrNull
                is JsonArray -> (d.firstOrNull() as? JsonObject)?.get("msg")?.jsonPrimitive?.contentOrNull
                    ?.removePrefix("Value error, ")
                else -> null
            }
        } catch (e: Exception) {
            null
        }
    }
}

/** Keeps the server's session cookie across app restarts (SharedPreferences, this app only). */
class PersistentCookieJar(context: Context) : CookieJar {
    private val prefs = context.getSharedPreferences("tethered.cookies", Context.MODE_PRIVATE)
    private val cache = mutableMapOf<String, MutableList<Cookie>>()

    @Synchronized
    override fun saveFromResponse(url: HttpUrl, cookies: List<Cookie>) {
        val list = load(url.host)
        for (c in cookies) {
            list.removeAll { it.name == c.name && it.path == c.path }
            if (c.expiresAt > System.currentTimeMillis()) list += c
        }
        cache[url.host] = list
        prefs.edit().putStringSet(url.host, list.map { it.toString() }.toSet()).apply()
    }

    @Synchronized
    override fun loadForRequest(url: HttpUrl): List<Cookie> {
        val now = System.currentTimeMillis()
        return load(url.host).filter { it.expiresAt > now && it.matches(url) }
    }

    @Synchronized
    fun clear() {
        cache.clear()
        prefs.edit().clear().apply()
    }

    private fun load(host: String): MutableList<Cookie> = cache.getOrPut(host) {
        val base = "http://$host/".toHttpUrlOrNull() ?: return@getOrPut mutableListOf()
        prefs.getStringSet(host, emptySet()).orEmpty().mapNotNull { Cookie.parse(base, it) }.toMutableList()
    }
}

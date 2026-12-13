package com.homeagent.phone

import android.content.ContentResolver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.OpenableColumns
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import okhttp3.MediaType
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okio.BufferedSink
import okio.source
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

const val EXTRA_SHARED_PATHS = "com.homeagent.phone.SHARED_PATHS"
const val EXTRA_SHARED_TEXT = "com.homeagent.phone.SHARED_TEXT"

/**
 * Share-sheet target ("Home Agent"). Uploads shared files to the gateway's
 * inbox (/api/uploads -> /home/pi/inbox/<date>/) while it still holds the
 * sender's read grant, then hands only the server paths (plus any shared text)
 * to MainActivity, which shows them as attachments on the composer.
 */
class ShareActivity : ComponentActivity() {
    private val message = mutableStateOf("Preparing…")
    private val failed = mutableStateOf(false)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setFinishOnTouchOutside(false)
        setContent {
            MaterialTheme {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    Surface(
                        shape = RoundedCornerShape(16.dp),
                        color = Color.White,
                        shadowElevation = 8.dp,
                        modifier = Modifier.padding(28.dp).fillMaxWidth()
                    ) {
                        Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                            Text("Home Agent", fontWeight = FontWeight.SemiBold, color = Color(0xFF15594F))
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                                if (!failed.value) CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.5.dp)
                                Text(message.value, color = if (failed.value) Color(0xFFC84132) else Color(0xFF1D2420))
                            }
                            if (failed.value) {
                                TextButton(onClick = { finish() }, modifier = Modifier.align(Alignment.End)) { Text("Close") }
                            }
                        }
                    }
                }
            }
        }
        // A recreated activity (rotation) must not upload the same files twice.
        if (savedInstanceState == null) handle(intent) else finish()
    }

    private fun handle(intent: Intent) {
        val uris = sharedUris(intent)
        val text = listOfNotNull(
            intent.getStringExtra(Intent.EXTRA_SUBJECT),
            intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString()
        ).map { it.trim() }.filter { it.isNotEmpty() }.distinct().joinToString("\n")
        if (uris.isEmpty()) {
            if (text.isEmpty()) fail("Nothing to share.") else openMain(emptyList(), text)
            return
        }
        val prefs = getSharedPreferences("home-agent", Context.MODE_PRIVATE)
        val gatewayUrl = prefs.getString("gateway_url", "http://192.168.10.217:8767").orEmpty()
        val token = prefs.getString("token", "").orEmpty()
        if (gatewayUrl.isBlank()) {
            fail("Set the gateway URL in Home Agent first.")
            return
        }
        thread(name = "home-agent-share") {
            val result = runCatching { upload(gatewayUrl, token, uris) }
            runOnUiThread {
                result.onSuccess { paths -> openMain(paths, text) }
                    .onFailure { fail("Upload failed: ${it.message ?: it.javaClass.simpleName}") }
            }
        }
    }

    private fun upload(gatewayUrl: String, token: String, uris: List<Uri>): List<String> {
        val client = OkHttpClient.Builder()
            .connectTimeout(20, TimeUnit.SECONDS)
            .writeTimeout(5, TimeUnit.MINUTES)
            .readTimeout(2, TimeUnit.MINUTES)
            .callTimeout(15, TimeUnit.MINUTES)
            .build()
        val paths = mutableListOf<String>()
        // One request per file: a 100 MB rejection then names the file, and
        // earlier files are already safe in the inbox.
        uris.forEachIndexed { index, uri ->
            val meta = describe(contentResolver, uri)
            runOnUiThread {
                val counter = if (uris.size > 1) " ${index + 1} of ${uris.size}" else ""
                message.value = "Uploading$counter: ${meta.name}${meta.size?.let { " (${formatSize(it)})" } ?: ""}"
            }
            val body = MultipartBody.Builder()
                .setType(MultipartBody.FORM)
                .addFormDataPart("files", meta.name, UriRequestBody(contentResolver, uri, meta.mime, meta.size))
                .build()
            val request = Request.Builder()
                .url("${gatewayUrl.trimEnd('/')}/api/uploads${tokenQuery(token)}")
                .post(body)
                .build()
            client.newCall(request).execute().use { response ->
                val raw = response.body?.string().orEmpty()
                if (!response.isSuccessful) {
                    val detail = runCatching { JSONObject(raw).optString("detail") }.getOrNull()
                    throw IllegalStateException(detail?.takeIf { it.isNotBlank() } ?: "HTTP ${response.code}")
                }
                val files = JSONObject(raw).getJSONArray("files")
                for (i in 0 until files.length()) paths += files.getJSONObject(i).getString("path")
            }
        }
        return paths
    }

    private fun openMain(paths: List<String>, text: String) {
        val main = Intent(this, MainActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            putStringArrayListExtra(EXTRA_SHARED_PATHS, ArrayList(paths))
            if (text.isNotEmpty()) putExtra(EXTRA_SHARED_TEXT, text)
        }
        startActivity(main)
        finish()
    }

    private fun fail(text: String) {
        failed.value = true
        message.value = text
    }
}


private data class SharedMeta(val name: String, val size: Long?, val mime: String)


@Suppress("DEPRECATION")
private fun sharedUris(intent: Intent): List<Uri> {
    val uris = mutableListOf<Uri>()
    when (intent.action) {
        Intent.ACTION_SEND -> {
            val uri = if (Build.VERSION.SDK_INT >= 33) {
                intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
            } else {
                intent.getParcelableExtra(Intent.EXTRA_STREAM) as? Uri
            }
            uri?.let(uris::add)
        }
        Intent.ACTION_SEND_MULTIPLE -> {
            val list = if (Build.VERSION.SDK_INT >= 33) {
                intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java)
            } else {
                intent.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM)
            }
            list?.let(uris::addAll)
        }
    }
    if (uris.isEmpty()) {
        intent.clipData?.let { clip -> for (i in 0 until clip.itemCount) clip.getItemAt(i).uri?.let(uris::add) }
    }
    return uris.distinct()
}


private fun describe(resolver: ContentResolver, uri: Uri): SharedMeta {
    var name: String? = null
    var size: Long? = null
    runCatching {
        resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { cursor ->
            if (cursor.moveToFirst()) {
                val nameIdx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                val sizeIdx = cursor.getColumnIndex(OpenableColumns.SIZE)
                if (nameIdx >= 0 && !cursor.isNull(nameIdx)) name = cursor.getString(nameIdx)
                if (sizeIdx >= 0 && !cursor.isNull(sizeIdx)) size = cursor.getLong(sizeIdx)
            }
        }
    }
    val mime = resolver.getType(uri) ?: "application/octet-stream"
    val fallback = uri.lastPathSegment?.substringAfterLast('/')?.takeIf { it.isNotBlank() } ?: "shared"
    var finalName = name?.takeIf { it.isNotBlank() } ?: fallback
    if (!finalName.contains('.')) {
        android.webkit.MimeTypeMap.getSingleton().getExtensionFromMimeType(mime)?.let { finalName = "$finalName.$it" }
    }
    return SharedMeta(finalName, size?.takeIf { it >= 0 }, mime)
}


private fun formatSize(bytes: Long): String = when {
    bytes >= 1_048_576 -> String.format("%.1f MB", bytes / 1_048_576.0)
    bytes >= 1024 -> "${bytes / 1024} KB"
    else -> "$bytes B"
}


private class UriRequestBody(
    private val resolver: ContentResolver,
    private val uri: Uri,
    mime: String,
    @Suppress("unused") private val length: Long?
) : RequestBody() {
    private val type = mime.toMediaTypeOrNull()
    override fun contentType(): MediaType? = type
    // Provider-reported sizes are not always exact; a wrong length aborts the
    // request, so stream with an unknown length instead.
    override fun contentLength(): Long = -1L
    override fun writeTo(sink: BufferedSink) {
        val input = resolver.openInputStream(uri) ?: throw IllegalStateException("Cannot open $uri")
        input.source().use { sink.writeAll(it) }
    }
}

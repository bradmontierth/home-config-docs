package com.homeagent.phone

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject

private val PanelColor = Color(0xFFFFFFFF)
private val InkColor = Color(0xFF1E2A26)
private val MutedColor = Color(0xFF62716B)
private val PrimaryColor = Color(0xFF1F7A6B)
private val SelectedColor = Color(0xFFE4F2ED)
private val LineColor = Color(0xFFD7E2DD)


/** One conversation: its newest session, and how many sessions it spans. */
data class Conversation(
    val rootId: String,
    val title: String,
    val summary: String,
    val sessionCount: Int,
    val latest: AgentSession
)


data class ChatHit(
    val rootId: String,
    val title: String,
    val summary: String,
    val snippet: String,
    val updatedAt: Double,
    val agent: String,
    val sessionId: String?,
    // Set for a terminal session that Home Agent has not opened yet.
    val external: ExternalSession?
)


private fun String.orNullText(): String? = takeIf { it.isNotBlank() && it != "null" }


private fun apiUrl(gatewayUrl: String, token: String, path: String, vararg query: Pair<String, String>) =
    "${gatewayUrl.trimEnd('/')}/api/$path".toHttpUrl().newBuilder().apply {
        query.forEach { (name, value) -> addQueryParameter(name, value) }
        if (token.isNotBlank()) addQueryParameter("token", token)
    }.build()


fun listConversations(client: OkHttpClient, gatewayUrl: String, token: String, callback: (Result<List<Conversation>>) -> Unit) {
    val url = runCatching { apiUrl(gatewayUrl, token, "conversations") }.getOrElse { return callback(Result.failure(it)) }
    client.newCall(Request.Builder().url(url).build()).enqueue(resultCallback(callback) { response ->
        val items = JSONArray(response.body?.string().orEmpty())
        (0 until items.length()).map { index ->
            val item = items.getJSONObject(index)
            val session = parseAgentSession(item)
            Conversation(
                rootId = session.rootSessionId ?: session.sessionId,
                title = session.displayTitle.ifBlank { session.title.ifBlank { session.sessionId } },
                summary = item.optString("summary"),
                sessionCount = item.optInt("session_count", 1),
                latest = session
            )
        }
    })
}


fun listConversationSessions(
    client: OkHttpClient, gatewayUrl: String, token: String, rootId: String, callback: (Result<List<AgentSession>>) -> Unit
) {
    val url = runCatching { apiUrl(gatewayUrl, token, "conversations/$rootId/sessions") }.getOrElse { return callback(Result.failure(it)) }
    client.newCall(Request.Builder().url(url).build()).enqueue(resultCallback(callback) { response ->
        val items = JSONArray(response.body?.string().orEmpty())
        (0 until items.length()).map { parseAgentSession(items.getJSONObject(it)) }
    })
}


fun searchChats(
    client: OkHttpClient, gatewayUrl: String, token: String, query: String, smart: Boolean, callback: (Result<List<ChatHit>>) -> Unit
) {
    val url = runCatching { apiUrl(gatewayUrl, token, "search", "q" to query, "smart" to smart.toString()) }
        .getOrElse { return callback(Result.failure(it)) }
    client.newCall(Request.Builder().url(url).build()).enqueue(resultCallback(callback) { response ->
        val items = JSONArray(response.body?.string().orEmpty())
        (0 until items.length()).map { index ->
            val item = items.getJSONObject(index)
            val title = item.optString("title")
            val agent = item.optString("agent", "claude")
            val updatedAt = item.optDouble("updated_at", 0.0)
            ChatHit(
                rootId = item.getString("root_id"),
                title = title,
                summary = item.optString("summary"),
                snippet = item.optString("snippet"),
                updatedAt = updatedAt,
                agent = agent,
                sessionId = item.optString("session_id").orNullText(),
                external = if (item.optString("kind") != "terminal") null else ExternalSession(
                    agent = agent,
                    threadId = item.optString("thread_id"),
                    title = title,
                    cwd = item.optString("cwd"),
                    updatedAt = updatedAt,
                    contextTokens = null,
                    live = false,
                    liveDetail = null
                )
            )
        }
    })
}


fun renameConversation(
    client: OkHttpClient, gatewayUrl: String, token: String, rootId: String, title: String, callback: (Result<String>) -> Unit
) {
    val url = runCatching { apiUrl(gatewayUrl, token, "conversations/$rootId/name") }.getOrElse { return callback(Result.failure(it)) }
    val body = JSONObject().put("title", title).toString().toRequestBody("application/json".toMediaType())
    client.newCall(Request.Builder().url(url).post(body).build()).enqueue(resultCallback(callback) { response ->
        JSONObject(response.body?.string().orEmpty()).optString("title")
    })
}


@Composable
fun SessionDrawer(
    conversations: List<Conversation>,
    loadError: String?,
    externalSessions: List<ExternalSession>,
    selectedRootId: String?,
    selectedSessionId: String?,
    search: (String, Boolean, (Result<List<ChatHit>>) -> Unit) -> Unit,
    loadSessions: (String, (Result<List<AgentSession>>) -> Unit) -> Unit,
    onAdopt: (ExternalSession) -> Unit,
    onRename: (rootId: String, title: String) -> Unit,
    onRefresh: () -> Unit,
    onDismiss: () -> Unit,
    onSelect: (AgentSession) -> Unit,
    onOpen: (sessionId: String, title: String) -> Unit
) {
    BackHandler(onBack = onDismiss)
    var showExternal by remember { mutableStateOf(false) }
    var query by remember { mutableStateOf("") }
    val expanded = remember { mutableStateMapOf<String, List<AgentSession>>() }
    Card(
        modifier = Modifier
            .fillMaxHeight()
            .fillMaxWidth(0.92f)
            .statusBarsPadding()
            .navigationBarsPadding()
            .imePadding()
            .padding(vertical = 8.dp),
        shape = RoundedCornerShape(topEnd = 8.dp, bottomEnd = 8.dp),
        colors = CardDefaults.cardColors(containerColor = PanelColor),
        border = BorderStroke(1.dp, LineColor)
    ) {
        Column(modifier = Modifier.fillMaxSize().padding(10.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            val keyboard = LocalSoftwareKeyboardController.current
            OutlinedTextField(
                value = query,
                onValueChange = { query = it },
                modifier = Modifier.fillMaxWidth(),
                placeholder = { Text("Search all chats") },
                singleLine = true,
                trailingIcon = {
                    if (query.isNotEmpty()) TextButton(onClick = { query = "" }) { Text("Clear", color = MutedColor) }
                },
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { keyboard?.hide() })
            )
            if (query.isNotBlank()) {
                SearchResults(
                    query = query.trim(),
                    search = search,
                    selectedRootId = selectedRootId,
                    onOpen = { hit ->
                        if (hit.external != null) onAdopt(hit.external)
                        else hit.sessionId?.let { onOpen(it, hit.title) }
                    },
                    onRename = onRename,
                    modifier = Modifier.weight(1f)
                )
            } else {
                Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    listOf(false to "Chats", true to "Terminal").forEach { (external, label) ->
                        TextButton(onClick = { showExternal = external }) {
                            Text(
                                label,
                                color = if (showExternal == external) PrimaryColor else MutedColor,
                                fontWeight = if (showExternal == external) FontWeight.Bold else FontWeight.Normal
                            )
                        }
                    }
                    Row(modifier = Modifier.weight(1f), horizontalArrangement = Arrangement.End) {
                        TextButton(onClick = onRefresh) { Text("Refresh", color = PrimaryColor) }
                        TextButton(onClick = onDismiss) { Text("Close", color = MutedColor) }
                    }
                }
                LazyColumn(modifier = Modifier.fillMaxWidth().weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (showExternal) {
                        if (externalSessions.isEmpty()) item { Text("No terminal sessions found.", color = MutedColor) }
                        items(externalSessions, key = { it.threadId }) { ExternalSessionRow(it) { onAdopt(it) } }
                        return@LazyColumn
                    }
                    loadError?.let { item { Text("Could not load chats: $it", color = Color(0xFFC84132)) } }
                    if (conversations.isEmpty() && loadError == null) item { Text("Loading chats...", color = MutedColor) }
                    conversations.forEach { chat ->
                        item(key = chat.rootId) {
                            val turns = expanded[chat.rootId]
                            ChatRow(
                                title = chat.title,
                                detail = listOf(formatSessionTime(chat.latest.startedAt), agentLabel(chat.latest.agent), chat.latest.status)
                                    .filter { it.isNotBlank() && it != "archived" }.joinToString(" - "),
                                body = "",
                                selected = chat.rootId == selectedRootId,
                                onClick = { onSelect(chat.latest) },
                                onLongClick = { onRename(chat.rootId, chat.title) },
                                action = if (chat.sessionCount < 2) null else if (turns == null) "${chat.sessionCount} parts" else "Hide",
                                onAction = {
                                    if (turns != null) expanded.remove(chat.rootId)
                                    else loadSessions(chat.rootId) { result -> result.onSuccess { expanded[chat.rootId] = it } }
                                }
                            )
                        }
                        items(expanded[chat.rootId].orEmpty(), key = { "part-${it.sessionId}" }) { session ->
                            SessionRow(session, session.sessionId == selectedSessionId, onSelect)
                        }
                    }
                }
            }
        }
    }
}


@Composable
private fun SearchResults(
    query: String,
    search: (String, Boolean, (Result<List<ChatHit>>) -> Unit) -> Unit,
    selectedRootId: String?,
    onOpen: (ChatHit) -> Unit,
    onRename: (String, String) -> Unit,
    modifier: Modifier
) {
    // Callbacks compare against this so a slow answer to an old query is dropped.
    val current = remember { arrayOf("") }
    current[0] = query
    var words by remember { mutableStateOf<List<ChatHit>?>(null) }
    var best by remember { mutableStateOf<List<ChatHit>>(emptyList()) }
    var bestState by remember { mutableStateOf("") }
    // The best guesses push the list down when they land; ignore a tap that was
    // already on its way to the row that used to be there.
    val shiftedAt = remember { longArrayOf(0L) }
    val listState = rememberLazyListState()
    LaunchedEffect(query) {
        best = emptyList()
        bestState = "Looking by meaning..."
        delay(200)
        search(query, false) { result ->
            if (current[0] != query) return@search
            words = result.getOrDefault(emptyList())
            result.onFailure { bestState = "Search failed: ${it.message?.take(120)}" }
        }
        delay(900)
        search(query, true) { result ->
            if (current[0] != query) return@search
            result.onSuccess {
                best = it
                bestState = if (it.isEmpty()) "No closer match by meaning" else ""
                shiftedAt[0] = System.currentTimeMillis()
            }.onFailure { bestState = "Search by meaning is unavailable right now" }
        }
    }
    LaunchedEffect(query, best) { listState.scrollToItem(0) }
    val open: (ChatHit) -> Unit = { if (System.currentTimeMillis() - shiftedAt[0] > 500) onOpen(it) }
    LazyColumn(state = listState, modifier = modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (bestState.isNotEmpty()) {
            item { Text(bestState, color = MutedColor, style = MaterialTheme.typography.bodySmall) }
        } else {
            section("Best guesses", best, "best", selectedRootId, open, onRename)
        }
        val shown = best.map { it.rootId }.toSet()
        val rest = words.orEmpty().filter { it.rootId !in shown }
        if (words != null && rest.isEmpty() && best.isEmpty()) item { Text("No chats contain those words.", color = MutedColor) }
        section("Word matches", rest, "word", selectedRootId, open, onRename)
    }
}


private fun LazyListScope.section(
    label: String,
    hits: List<ChatHit>,
    keyPrefix: String,
    selectedRootId: String?,
    onOpen: (ChatHit) -> Unit,
    onRename: (String, String) -> Unit
) {
    if (hits.isEmpty()) return
    item(key = label) { Text(label, color = PrimaryColor, fontWeight = FontWeight.Bold, style = MaterialTheme.typography.bodySmall) }
    items(hits, key = { "$keyPrefix-${it.rootId}" }) { hit ->
        ChatRow(
            title = hit.title,
            detail = listOf(formatSessionTime(hit.updatedAt), agentLabel(hit.agent) + if (hit.external != null) " in a terminal" else "")
                .filter { it.isNotBlank() }.joinToString(" - "),
            body = hit.snippet.ifBlank { hit.summary },
            selected = hit.rootId == selectedRootId,
            onClick = { onOpen(hit) },
            onLongClick = { onRename(hit.rootId, hit.title) }
        )
    }
}


@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun ChatRow(
    title: String,
    detail: String,
    body: String,
    selected: Boolean,
    onClick: () -> Unit,
    onLongClick: () -> Unit,
    action: String? = null,
    onAction: () -> Unit = {}
) {
    val shape = RoundedCornerShape(8.dp)
    Card(
        modifier = Modifier.fillMaxWidth().clip(shape).combinedClickable(onClick = onClick, onLongClick = onLongClick),
        shape = shape,
        colors = CardDefaults.cardColors(containerColor = if (selected) SelectedColor else PanelColor),
        border = BorderStroke(1.dp, if (selected) PrimaryColor else LineColor)
    ) {
        Row(modifier = Modifier.padding(start = 12.dp, end = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(modifier = Modifier.weight(1f).padding(vertical = 10.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(title, color = InkColor, fontWeight = FontWeight.Bold, maxLines = 2, overflow = TextOverflow.Ellipsis)
                if (body.isNotBlank()) {
                    Text(body, color = InkColor, style = MaterialTheme.typography.bodySmall, maxLines = 3, overflow = TextOverflow.Ellipsis)
                }
                Text(detail, color = MutedColor, style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            action?.let { TextButton(onClick = onAction) { Text(it, color = MutedColor, style = MaterialTheme.typography.bodySmall) } }
        }
    }
}


@Composable
fun RenameDialog(currentTitle: String, onSave: (String) -> Unit, onDismiss: () -> Unit) {
    var title by remember(currentTitle) { mutableStateOf(currentTitle) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Rename chat") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(value = title, onValueChange = { title = it }, modifier = Modifier.fillMaxWidth())
                Text(
                    "Your name stays until you change it. Leave it empty to go back to automatic naming.",
                    color = MutedColor,
                    style = MaterialTheme.typography.bodySmall
                )
            }
        },
        confirmButton = { TextButton(onClick = { onSave(title.trim()) }) { Text("Save") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } }
    )
}

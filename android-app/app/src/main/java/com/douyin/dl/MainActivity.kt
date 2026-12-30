package com.douyin.dl

import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.BitmapFactory
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.view.inputmethod.EditorInfo
import android.widget.EditText
import android.widget.ImageView
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

data class TaskItem(
    val id: String,
    val url: String,
    var title: String,
    var status: String, // downloading / done / error
    var percent: Int,
    var message: String,
    var time: String,
    var uriString: String? = null,
    var coverPath: String? = null
)

class MainActivity : AppCompatActivity() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private lateinit var etUrl: EditText
    private lateinit var tvStatus: TextView
    private lateinit var tvHistoryTitle: TextView
    private lateinit var tvEmpty: TextView
    private lateinit var rvHistory: RecyclerView
    private val tasks = mutableListOf<TaskItem>()
    private lateinit var adapter: TaskAdapter
    private var lastClipSeen: String = ""

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        // 彻底修复 Android 15 两侧贴边：系统栏 inset 叠加固定 18dp 左右留白
        val root = findViewById<View>(R.id.root_container)
        val baseH = dp(18)
        val baseTop = dp(14)
        val baseBottom = dp(12)
        ViewCompat.setOnApplyWindowInsetsListener(root) { v, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            v.setPadding(
                bars.left + baseH,
                bars.top + baseTop,
                bars.right + baseH,
                bars.bottom + baseBottom
            )
            insets
        }

        etUrl = findViewById(R.id.et_url)
        tvStatus = findViewById(R.id.tv_status)
        tvHistoryTitle = findViewById(R.id.tv_history_title)
        tvEmpty = findViewById(R.id.tv_empty)
        rvHistory = findViewById(R.id.rv_history)

        loadHistory()
        adapter = TaskAdapter(
            tasks,
            onOpen = { item -> openMedia(item.uriString) },
            onLocation = { openDownloadsFolder() },
            onRetry = { item -> startDownload(item.url) }
        )
        rvHistory.layoutManager = LinearLayoutManager(this)
        rvHistory.adapter = adapter
        refreshHeader()

        findViewById<TextView>(R.id.btn_download).setOnClickListener { submitInput() }
        findViewById<TextView>(R.id.btn_paste).setOnClickListener { pasteFromClipboard(true) }
        findViewById<TextView>(R.id.btn_clear_input).setOnClickListener {
            etUrl.setText("")
            showStatus("")
        }
        findViewById<TextView>(R.id.btn_clear_history).setOnClickListener {
            tasks.removeAll { it.status != "downloading" }
            saveHistory()
            adapter.notifyDataSetChanged()
            refreshHeader()
        }
        etUrl.setOnEditorActionListener { _, actionId, _ ->
            if (actionId == EditorInfo.IME_ACTION_GO || actionId == EditorInfo.IME_ACTION_DONE) {
                submitInput()
                true
            } else false
        }

        handleShareIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleShareIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        // 自动检测剪贴板，仅填入输入框等待点击「下载」确认，绝不自动开下
        window.decorView.postDelayed({ pasteFromClipboard(false) }, 180)
    }

    private fun showStatus(msg: String, colorHex: String = "#141518") {
        tvStatus.setTextColor(Color.parseColor(colorHex))
        tvStatus.text = msg
    }

    private fun handleShareIntent(intent: Intent?) {
        if (intent?.action == Intent.ACTION_SEND && intent.type == "text/plain") {
            val shared = intent.getStringExtra(Intent.EXTRA_TEXT)
            val url = DouyinEngine.extractFirstUrl(shared)
            if (url != null) {
                etUrl.setText(url)
                etUrl.setSelection(url.length)
                showStatus("已填入分享链接，点「下载」确认")
            }
        }
    }

    private fun pasteFromClipboard(manual: Boolean) {
        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        val clip = cm.primaryClip
        val raw = if (clip != null && clip.itemCount > 0) clip.getItemAt(0).coerceToText(this).toString() else ""
        if (raw.isBlank()) {
            if (manual) showStatus("剪贴板为空", "#6B7280")
            return
        }
        if (!manual && raw == lastClipSeen) return
        val url = DouyinEngine.extractFirstUrl(raw)
        if (url != null) {
            lastClipSeen = raw
            etUrl.setText(url)
            etUrl.setSelection(url.length)
            showStatus("已填入链接，点「下载」确认")
        } else if (manual) {
            etUrl.setText(raw)
            showStatus("未识别到链接", "#C81E1E")
        }
    }

    private fun submitInput() {
        val raw = etUrl.text.toString().trim()
        val url = DouyinEngine.extractFirstUrl(raw)
        if (url == null) {
            showStatus("请填入有效链接", "#C81E1E")
            return
        }
        etUrl.setText("")
        showStatus("")
        startDownload(url)
    }

    private fun startDownload(url: String) {
        val now = SimpleDateFormat("HH:mm:ss", Locale.getDefault()).format(Date())
        val item = TaskItem(
            id = "${System.nanoTime()}",
            url = url,
            title = url,
            status = "downloading",
            percent = 0,
            message = "正在解析…",
            time = now
        )
        tasks.add(0, item)
        adapter.notifyItemInserted(0)
        rvHistory.scrollToPosition(0)
        refreshHeader()

        scope.launch {
            val res = withContext(Dispatchers.IO) {
                DouyinEngine.download(applicationContext, url) { pct, title, msg, coverPath ->
                    runOnUiThread {
                        val idx = tasks.indexOfFirst { it.id == item.id }
                        if (idx >= 0 && tasks[idx].status == "downloading") {
                            tasks[idx].percent = pct
                            tasks[idx].title = title
                            tasks[idx].message = msg
                            if (coverPath != null) tasks[idx].coverPath = coverPath
                            adapter.notifyItemChanged(idx, "progress")
                        }
                    }
                }
            }
            val idx = tasks.indexOfFirst { it.id == item.id }
            if (idx >= 0) {
                tasks[idx].status = if (res.success) "done" else "error"
                tasks[idx].percent = if (res.success) 100 else 0
                tasks[idx].title = res.title
                tasks[idx].message = res.message
                tasks[idx].uriString = res.uriString
                if (res.coverPath != null) tasks[idx].coverPath = res.coverPath
                adapter.notifyItemChanged(idx)
                saveHistory()
                refreshHeader()
                showStatus(if (res.success) "" else res.message, "#C81E1E")
            }
        }
    }

    private fun openMedia(uriStr: String?) {
        if (uriStr.isNullOrBlank()) {
            Toast.makeText(this, "文件引用不可用", Toast.LENGTH_SHORT).show()
            return
        }
        try {
            val uri = Uri.parse(uriStr)
            val mime = if (uriStr.endsWith(".jpeg", true) || uriStr.endsWith(".jpg", true)) "image/*" else "video/*"
            startActivity(Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, mime)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            })
        } catch (_: Exception) {
            Toast.makeText(this, "没有可打开该文件的应用", Toast.LENGTH_SHORT).show()
        }
    }

    private fun openDownloadsFolder() {
        try {
            startActivity(Intent("android.intent.action.VIEW_DOWNLOADS"))
        } catch (_: Exception) {
            Toast.makeText(this, "请前往 Download/Douyin 查看", Toast.LENGTH_SHORT).show()
        }
    }

    private fun refreshHeader() {
        tvHistoryTitle.text = if (tasks.isEmpty()) "最近记录" else "最近记录 · ${tasks.size}"
        tvEmpty.visibility = if (tasks.isEmpty()) View.VISIBLE else View.GONE
        rvHistory.visibility = if (tasks.isEmpty()) View.GONE else View.VISIBLE
    }

    private fun saveHistory() {
        val arr = JSONArray()
        tasks.take(50).forEach {
            arr.put(JSONObject().apply {
                put("id", it.id)
                put("url", it.url)
                put("title", it.title)
                put("status", it.status)
                put("percent", it.percent)
                put("message", it.message)
                put("time", it.time)
                put("uriString", it.uriString ?: "")
                put("coverPath", it.coverPath ?: "")
            })
        }
        getSharedPreferences("douyin_dl", Context.MODE_PRIVATE).edit().putString("history", arr.toString()).apply()
    }

    private fun loadHistory() {
        val raw = getSharedPreferences("douyin_dl", Context.MODE_PRIVATE).getString("history", null) ?: return
        try {
            val arr = JSONArray(raw)
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                val status = o.optString("status", "done")
                tasks.add(
                    TaskItem(
                        id = o.optString("id"),
                        url = o.optString("url"),
                        title = o.optString("title"),
                        status = if (status == "downloading") "error" else status,
                        percent = o.optInt("percent", 0),
                        message = o.optString("message"),
                        time = o.optString("time"),
                        uriString = o.optString("uriString").takeIf { it.isNotBlank() },
                        coverPath = o.optString("coverPath").takeIf { it.isNotBlank() }
                    )
                )
            }
        } catch (_: Exception) {
        }
    }
}

class TaskAdapter(
    private val items: List<TaskItem>,
    private val onOpen: (TaskItem) -> Unit,
    private val onLocation: (TaskItem) -> Unit,
    private val onRetry: (TaskItem) -> Unit
) : RecyclerView.Adapter<TaskAdapter.VH>() {

    class VH(v: View) : RecyclerView.ViewHolder(v) {
        val ivThumb: ImageView = v.findViewById(R.id.iv_thumb)
        val tvOverlay: TextView = v.findViewById(R.id.tv_thumb_overlay)
        val title: TextView = v.findViewById(R.id.tv_title)
        val pb: ProgressBar = v.findViewById(R.id.pb_download)
        val msg: TextView = v.findViewById(R.id.tv_message)
        val btnLoc: TextView = v.findViewById(R.id.btn_loc)
        val btnAction: TextView = v.findViewById(R.id.btn_action)
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): VH {
        val v = LayoutInflater.from(parent.context).inflate(R.layout.item_task, parent, false)
        return VH(v)
    }

    override fun getItemCount(): Int = items.size

    private fun bindCover(holder: VH, item: TaskItem) {
        val cp = item.coverPath
        if (!cp.isNullOrBlank() && File(cp).exists()) {
            val bmp = BitmapFactory.decodeFile(cp)
            if (bmp != null) {
                holder.ivThumb.setImageBitmap(bmp)
                holder.ivThumb.setBackgroundResource(R.drawable.bg_thumb)
                return
            }
        }
        holder.ivThumb.setImageDrawable(null)
    }

    override fun onBindViewHolder(holder: VH, position: Int) {
        val item = items[position]
        holder.title.text = item.title
        holder.msg.text = item.message
        bindCover(holder, item)

        when (item.status) {
            "downloading" -> {
                holder.tvOverlay.text = if (item.percent > 0) "${item.percent}%" else "解析"
                holder.tvOverlay.setTextColor(Color.parseColor("#0071E3"))
                holder.tvOverlay.textSize = 11.5f
                if (item.coverPath.isNullOrBlank()) {
                    holder.ivThumb.setBackgroundResource(R.drawable.bg_thumb_dl)
                    holder.tvOverlay.setBackgroundColor(Color.TRANSPARENT)
                } else {
                    holder.tvOverlay.setTextColor(Color.WHITE)
                    holder.tvOverlay.setBackgroundColor(Color.parseColor("#66000000"))
                }
                holder.pb.visibility = View.VISIBLE
                holder.pb.progress = item.percent
                holder.btnLoc.visibility = View.GONE
                holder.btnAction.visibility = View.GONE
            }
            "error" -> {
                holder.ivThumb.setBackgroundResource(R.drawable.bg_thumb_err)
                holder.tvOverlay.text = "失败"
                holder.tvOverlay.textSize = 11f
                holder.tvOverlay.setTextColor(Color.parseColor("#C81E1E"))
                holder.tvOverlay.setBackgroundColor(Color.TRANSPARENT)
                holder.pb.visibility = View.GONE
                holder.btnLoc.visibility = View.GONE
                holder.btnAction.visibility = View.VISIBLE
                holder.btnAction.text = "重试"
                holder.btnAction.setOnClickListener { onRetry(item) }
            }
            else -> {
                if (item.coverPath.isNullOrBlank()) {
                    holder.ivThumb.setBackgroundResource(R.drawable.bg_thumb)
                    holder.tvOverlay.text = "▶"
                    holder.tvOverlay.textSize = 14f
                    holder.tvOverlay.setTextColor(Color.parseColor("#E6FFFFFF"))
                    holder.tvOverlay.setBackgroundColor(Color.TRANSPARENT)
                } else {
                    holder.tvOverlay.text = ""
                    holder.tvOverlay.setBackgroundColor(Color.TRANSPARENT)
                }
                holder.pb.visibility = View.GONE
                holder.btnLoc.visibility = View.VISIBLE
                holder.btnLoc.setOnClickListener { onLocation(item) }
                holder.btnAction.visibility = View.VISIBLE
                holder.btnAction.text = "打开"
                holder.btnAction.setOnClickListener { onOpen(item) }
            }
        }
    }

    override fun onBindViewHolder(holder: VH, position: Int, payloads: MutableList<Any>) {
        if (payloads.contains("progress")) {
            val item = items[position]
            bindCover(holder, item)
            holder.tvOverlay.text = if (item.percent > 0) "${item.percent}%" else "解析"
            if (!item.coverPath.isNullOrBlank()) {
                holder.tvOverlay.setTextColor(Color.WHITE)
                holder.tvOverlay.setBackgroundColor(Color.parseColor("#66000000"))
            }
            holder.title.text = item.title
            holder.msg.text = item.message
            holder.pb.progress = item.percent
        } else {
            super.onBindViewHolder(holder, position, payloads)
        }
    }
}

package com.douyin.dl

import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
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
import androidx.recyclerview.widget.GridLayoutManager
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
    var author: String = "",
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

        val root = findViewById<View>(R.id.root_container)
        val baseH = dp(16)
        val baseTop = dp(12)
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
            onRetry = { item -> startDownload(item.url) },
            onDelete = { item -> deleteSingle(item) }
        )
        rvHistory.layoutManager = GridLayoutManager(this, 2)
        rvHistory.adapter = adapter
        refreshHeader()

        findViewById<TextView>(R.id.btn_download).setOnClickListener { submitInput() }
        findViewById<TextView>(R.id.btn_paste).setOnClickListener { pasteFromClipboard(true) }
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
        window.decorView.postDelayed({ pasteFromClipboard(false) }, 180)
    }

    private fun showStatus(msg: String, colorHex: String = "#6E7480") {
        val text = if (msg.isBlank()) "已保存至 Download/WD40" else msg
        tvStatus.setTextColor(Color.parseColor(colorHex))
        tvStatus.text = text
    }

    private fun handleShareIntent(intent: Intent?) {
        if (intent?.action == Intent.ACTION_SEND && intent.type == "text/plain") {
            val shared = intent.getStringExtra(Intent.EXTRA_TEXT)
            val url = DouyinEngine.extractFirstUrl(shared)
            if (url != null) {
                etUrl.setText(url)
                etUrl.setSelection(url.length)
                showStatus("已填入分享链接，点「下载」确认", "#141518")
            }
        }
    }

    private fun pasteFromClipboard(manual: Boolean) {
        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        val clip = cm.primaryClip
        val raw = if (clip != null && clip.itemCount > 0) clip.getItemAt(0).coerceToText(this).toString() else ""
        if (raw.isBlank()) {
            if (manual) showStatus("剪贴板为空", "#6E7480")
            return
        }
        if (!manual && raw == lastClipSeen) return
        val url = DouyinEngine.extractFirstUrl(raw)
        if (url != null) {
            lastClipSeen = raw
            etUrl.setText(url)
            etUrl.setSelection(url.length)
            showStatus("已填入链接，点「下载」确认", "#141518")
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

    private fun deleteSingle(item: TaskItem) {
        val idx = tasks.indexOfFirst { it.id == item.id }
        if (idx >= 0) {
            tasks.removeAt(idx)
            adapter.notifyItemRemoved(idx)
            saveHistory()
            refreshHeader()
        }
    }

    private fun startDownload(url: String) {
        val now = SimpleDateFormat("MM-dd HH:mm", Locale.getDefault()).format(Date())
        val item = TaskItem(
            id = "${System.nanoTime()}",
            url = url,
            title = url,
            status = "downloading",
            percent = 0,
            message = "正在解析…",
            time = now,
            author = ""
        )
        tasks.add(0, item)
        adapter.notifyItemInserted(0)
        rvHistory.scrollToPosition(0)
        refreshHeader()

        scope.launch {
            val res = withContext(Dispatchers.IO) {
                DouyinEngine.download(applicationContext, url) { pct, title, msg, coverPath, author ->
                    runOnUiThread {
                        val idx = tasks.indexOfFirst { it.id == item.id }
                        if (idx >= 0 && tasks[idx].status == "downloading") {
                            tasks[idx].percent = pct
                            tasks[idx].title = DouyinEngine.stripExt(title)
                            tasks[idx].message = msg
                            if (author.isNotBlank()) tasks[idx].author = author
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
                tasks[idx].title = DouyinEngine.stripExt(res.title)
                tasks[idx].message = res.message
                if (res.author.isNotBlank()) tasks[idx].author = res.author
                tasks[idx].uriString = res.uriString
                if (res.coverPath != null) tasks[idx].coverPath = res.coverPath
                adapter.notifyItemChanged(idx)
                saveHistory()
                refreshHeader()
                showStatus(if (res.success) "" else res.message, if (res.success) "#6E7480" else "#C81E1E")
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
            Toast.makeText(this, "请前往 Download/WD40 查看", Toast.LENGTH_SHORT).show()
        }
    }

    private fun refreshHeader() {
        tvHistoryTitle.text = "最近记录 (${tasks.size})"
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
                put("author", it.author)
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
                // 清理旧版本记录中残留的过程耗时与 .mp4 后缀
                val cleanTitle = DouyinEngine.stripExt(o.optString("title"))
                val cleanMsg = o.optString("message").replace(Regex("\\s*·\\s*\\d+(?:\\.\\d+)?s$"), "")
                tasks.add(
                    TaskItem(
                        id = o.optString("id"),
                        url = o.optString("url"),
                        title = cleanTitle,
                        status = if (status == "downloading") "error" else status,
                        percent = o.optInt("percent", 0),
                        message = cleanMsg,
                        time = o.optString("time"),
                        author = o.optString("author", ""),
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
    private val onRetry: (TaskItem) -> Unit,
    private val onDelete: (TaskItem) -> Unit
) : RecyclerView.Adapter<TaskAdapter.VH>() {

    private val coverCache = HashMap<String, Bitmap>()
    private val lumaCache = HashMap<String, Double>()

    class VH(v: View) : RecyclerView.ViewHolder(v) {
        val flCover: View = v.findViewById(R.id.fl_cover)
        val ivCover: ImageView = v.findViewById(R.id.iv_cover)
        val tvState: TextView = v.findViewById(R.id.tv_cover_state)
        val btnDelete: ImageView = v.findViewById(R.id.btn_delete_card)
        val title: TextView = v.findViewById(R.id.tv_title)
        val meta: TextView = v.findViewById(R.id.tv_meta)
        val llProgress: View = v.findViewById(R.id.ll_progress)
        val pb: ProgressBar = v.findViewById(R.id.pb_download)
        val tvProgressText: TextView = v.findViewById(R.id.tv_progress_text)
        val llFooter: View = v.findViewById(R.id.ll_footer)
        val tvSpec: TextView = v.findViewById(R.id.tv_spec)
        val btnLoc: TextView = v.findViewById(R.id.btn_loc)
        val btnAction: TextView = v.findViewById(R.id.btn_action)
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): VH {
        val v = LayoutInflater.from(parent.context).inflate(R.layout.item_task, parent, false)
        // 按实际列宽动态锁定 3:4 竖屏全画幅比例
        v.findViewById<View>(R.id.fl_cover).post {
            val cover = v.findViewById<View>(R.id.fl_cover)
            val w = cover.width
            if (w > 0) {
                val targetH = (w * 4) / 3
                if (cover.layoutParams.height != targetH) {
                    cover.layoutParams.height = targetH
                    cover.requestLayout()
                }
            }
        }
        return VH(v)
    }

    override fun getItemCount(): Int = items.size

    private fun sampleTopRightLuma(bmp: Bitmap): Double {
        val w = bmp.width
        val h = bmp.height
        if (w <= 0 || h <= 0) return 220.0
        val x0 = (w * 0.72).toInt().coerceIn(0, w - 1)
        val y1 = (h * 0.22).toInt().coerceIn(1, h)
        val stepX = maxOf(1, (w - x0) / 10)
        val stepY = maxOf(1, y1 / 10)
        var sum = 0.0
        var cnt = 0
        var y = 0
        while (y < y1) {
            var x = x0
            while (x < w) {
                val px = bmp.getPixel(x, y)
                sum += 0.299 * Color.red(px) + 0.587 * Color.green(px) + 0.114 * Color.blue(px)
                cnt++
                x += stepX
            }
            y += stepY
        }
        return if (cnt > 0) sum / cnt else 220.0
    }

    private fun applyCloseContrast(btn: ImageView, luma: Double) {
        btn.setColorFilter(if (luma < 145.0) Color.WHITE else Color.parseColor("#141518"))
    }

    private fun bindCover(holder: VH, item: TaskItem): Boolean {
        val cp = item.coverPath
        if (!cp.isNullOrBlank() && File(cp).exists()) {
            val bmp = coverCache.getOrPut(cp) { BitmapFactory.decodeFile(cp) ?: return false }
            val luma = lumaCache.getOrPut(cp) { sampleTopRightLuma(bmp) }
            holder.ivCover.setImageBitmap(bmp)
            applyCloseContrast(holder.btnDelete, luma)
            return true
        }
        holder.ivCover.setImageDrawable(null)
        applyCloseContrast(holder.btnDelete, 232.0)
        return false
    }

    private fun buildMeta(item: TaskItem): String {
        val authorPart = if (item.author.isNotBlank()) "@${item.author}" else ""
        val timePart = if (item.status == "downloading") "下载中" else item.time
        return when {
            authorPart.isNotBlank() && timePart.isNotBlank() -> "$authorPart · $timePart"
            authorPart.isNotBlank() -> authorPart
            else -> timePart
        }
    }

    override fun onBindViewHolder(holder: VH, position: Int) {
        val item = items[position]
        holder.title.text = DouyinEngine.stripExt(item.title)
        holder.meta.text = buildMeta(item)
        val hasCover = bindCover(holder, item)

        holder.btnDelete.setOnClickListener { onDelete(item) }

        when (item.status) {
            "downloading" -> {
                holder.flCover.setBackgroundColor(Color.parseColor("#E8ECF1"))
                holder.tvState.visibility = if (hasCover) View.GONE else View.VISIBLE
                holder.tvState.text = if (item.percent > 0) "下载中" else "正在解析…"
                holder.tvState.setTextColor(Color.parseColor("#9AA0AA"))
                holder.llProgress.visibility = View.VISIBLE
                holder.pb.progress = item.percent
                holder.tvProgressText.text = item.message
                holder.llFooter.visibility = View.GONE
                holder.flCover.setOnClickListener(null)
            }
            "error" -> {
                holder.flCover.setBackgroundColor(Color.parseColor("#1AD70015"))
                holder.tvState.visibility = View.VISIBLE
                holder.tvState.text = "解析失败"
                holder.tvState.setTextColor(Color.parseColor("#C81E1E"))
                holder.llProgress.visibility = View.GONE
                holder.llFooter.visibility = View.VISIBLE
                holder.tvSpec.text = item.message
                holder.tvSpec.setTextColor(Color.parseColor("#C81E1E"))
                holder.btnLoc.visibility = View.GONE
                holder.btnAction.visibility = View.VISIBLE
                holder.btnAction.text = "重试"
                holder.btnAction.setOnClickListener { onRetry(item) }
                holder.flCover.setOnClickListener(null)
            }
            else -> {
                holder.flCover.setBackgroundColor(Color.parseColor("#E8ECF1"))
                holder.tvState.visibility = if (hasCover) View.GONE else View.VISIBLE
                holder.tvState.text = "▶"
                holder.tvState.setTextColor(Color.parseColor("#6E7480"))
                holder.llProgress.visibility = View.GONE
                holder.llFooter.visibility = View.VISIBLE
                holder.tvSpec.text = item.message
                holder.tvSpec.setTextColor(Color.parseColor("#6E7480"))
                holder.btnLoc.visibility = View.VISIBLE
                holder.btnLoc.setOnClickListener { onLocation(item) }
                holder.btnAction.visibility = View.VISIBLE
                holder.btnAction.text = "打开"
                holder.btnAction.setOnClickListener { onOpen(item) }
                holder.flCover.setOnClickListener { onOpen(item) }
            }
        }
    }

    override fun onBindViewHolder(holder: VH, position: Int, payloads: MutableList<Any>) {
        if (payloads.contains("progress")) {
            val item = items[position]
            val hasCover = bindCover(holder, item)
            holder.tvState.visibility = if (hasCover) View.GONE else View.VISIBLE
            holder.tvState.text = if (item.percent > 0) "下载中" else "正在解析…"
            holder.title.text = DouyinEngine.stripExt(item.title)
            holder.meta.text = buildMeta(item)
            holder.pb.progress = item.percent
            holder.tvProgressText.text = item.message
        } else {
            super.onBindViewHolder(holder, position, payloads)
        }
    }
}

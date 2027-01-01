package com.douyin.dl

import android.content.ContentValues
import android.content.Context
import android.media.MediaScannerConnection
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.io.RandomAccessFile
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicLong
import java.util.regex.Pattern

object DouyinEngine {

    private const val MOBILE_UA =
        "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) " +
            "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1"

    private val URL_PATTERN = Pattern.compile(
        "https?://(?:v\\.douyin\\.com|www\\.douyin\\.com|www\\.iesdouyin\\.com|vm\\.tiktok\\.com|vt\\.tiktok\\.com|www\\.tiktok\\.com)/[A-Za-z0-9._~:/?#\\[\\]@!$&'()*+,;=%-]+",
        Pattern.CASE_INSENSITIVE
    )
    private val AWEME_ID_PATTERN = Pattern.compile("/(?:video|note)/(\\d+)")
    private val ROUTER_DATA_PATTERN = Pattern.compile("_ROUTER_DATA\\s*=\\s*(\\{.*?\\})\\s*</script>", Pattern.DOTALL)
    private val SAFE_NAME_PATTERN = Pattern.compile("[\\\\/:*?\"<>|\\r\\n\\t]+")

    fun extractFirstUrl(text: String?): String? {
        if (text.isNullOrBlank()) return null
        val m = URL_PATTERN.matcher(text)
        if (!m.find()) return null
        return m.group(0)?.trimEnd('.', ',', ';', ':', '!', '?', ')', ']', '}', '，', '。', '；', '：', '！', '？', '）', '》', '】', '」', '』', '\'', '"', '`')
    }

    data class Result(
        val success: Boolean,
        val title: String,
        val message: String,
        val uriString: String? = null,
        val coverPath: String? = null,
        val author: String = ""
    )

    private fun openGet(urlStr: String, range: String? = null, followRedirect: Boolean = true): HttpURLConnection {
        val conn = URL(urlStr).openConnection() as HttpURLConnection
        conn.requestMethod = "GET"
        conn.connectTimeout = 15000
        conn.readTimeout = 60000
        conn.instanceFollowRedirects = followRedirect
        conn.setRequestProperty("User-Agent", MOBILE_UA)
        if (range != null) conn.setRequestProperty("Range", range)
        return conn
    }

    private fun fetchTextAndFinalUrl(startUrl: String): Pair<String, String> {
        var current = startUrl
        repeat(8) {
            val conn = openGet(current, followRedirect = false)
            conn.connect()
            val code = conn.responseCode
            val loc = conn.getHeaderField("Location")
            if (code in 300..399 && !loc.isNullOrBlank()) {
                current = if (loc.startsWith("http")) loc else URL(URL(current), loc).toString()
                conn.disconnect()
            } else {
                val body = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
                conn.disconnect()
                return current to body
            }
        }
        throw RuntimeException("跳转次数过多")
    }

    private fun resolveFinalUrl(startUrl: String): String {
        var current = startUrl
        repeat(8) {
            val conn = openGet(current, range = "bytes=0-0", followRedirect = false)
            conn.connect()
            val code = conn.responseCode
            val loc = conn.getHeaderField("Location")
            conn.disconnect()
            if (code in 300..399 && !loc.isNullOrBlank()) {
                current = if (loc.startsWith("http")) loc else URL(URL(current), loc).toString()
            } else {
                return current
            }
        }
        return current
    }

    private fun findJsonKey(obj: Any?, target: String): Any? {
        when (obj) {
            is JSONObject -> {
                if (obj.has(target)) return obj.get(target)
                val keys = obj.keys()
                while (keys.hasNext()) {
                    val found = findJsonKey(obj.opt(keys.next()), target)
                    if (found != null) return found
                }
            }
            is JSONArray -> {
                for (i in 0 until obj.length()) {
                    val found = findJsonKey(obj.opt(i), target)
                    if (found != null) return found
                }
            }
        }
        return null
    }

    private fun sanitizeName(raw: String, fallback: String): String {
        val s = SAFE_NAME_PATTERN.matcher(raw).replaceAll(" ").trim().trim('.').replace(Regex("\\s+"), " ")
        val cut = if (s.length > 70) s.substring(0, 70).trimEnd() else s
        return if (cut.isNotBlank()) cut else fallback
    }

    private fun saveCover(context: Context, awemeId: String, coverUrl: String?): String? {
        if (coverUrl.isNullOrBlank()) return null
        return try {
            val dir = File(context.filesDir, "covers").apply { mkdirs() }
            val out = File(dir, "c_$awemeId.jpg")
            val conn = openGet(coverUrl)
            conn.connect()
            conn.inputStream.use { ins -> FileOutputStream(out).use { ins.copyTo(it) } }
            conn.disconnect()
            if (out.length() > 100) out.absolutePath else null
        } catch (_: Exception) {
            null
        }
    }

    fun stripExt(name: String): String =
        name.replace(Regex("\\.(?:mp4|mov|mkv|webm|jpeg|jpg)$", RegexOption.IGNORE_CASE), "").trim()

    fun download(
        context: Context,
        shareUrl: String,
        onProgress: (pct: Int, title: String, msg: String, coverPath: String?, author: String) -> Unit
    ): Result {
        try {
            onProgress(0, shareUrl, "正在解析…", null, "")
            var (finalUrl, html) = fetchTextAndFinalUrl(shareUrl)
            val mId = AWEME_ID_PATTERN.matcher(finalUrl)
            if (!mId.find()) {
                return Result(false, shareUrl, "未能识别作品 ID")
            }
            val awemeId = mId.group(1)!!
            if (!finalUrl.contains("iesdouyin.com/share/")) {
                val res = fetchTextAndFinalUrl("https://www.iesdouyin.com/share/video/$awemeId/")
                html = res.second
            }

            val mData = ROUTER_DATA_PATTERN.matcher(html)
            if (!mData.find()) {
                return Result(false, shareUrl, "未获取到作品数据（可能已删除或为私密作品）")
            }

            val root = JSONObject(mData.group(1)!!)
            val items = findJsonKey(root, "item_list") as? JSONArray
            if (items == null || items.length() == 0) {
                return Result(false, shareUrl, "分享页未返回作品信息")
            }

            val item = items.getJSONObject(0)
            val desc = item.optString("desc", "")
            val author = item.optJSONObject("author")?.optString("nickname", "")?.trim().orEmpty()
            val title = sanitizeName(desc, "douyin_$awemeId")
            val coverUrl = item.optJSONObject("video")?.optJSONObject("cover")?.optJSONArray("url_list")?.optString(0)
                ?: item.optJSONArray("images")?.optJSONObject(0)?.optJSONArray("url_list")?.optString(0)
            val coverPath = saveCover(context, awemeId, coverUrl)
            if (coverPath != null) onProgress(0, title, "准备下载…", coverPath, author)

            // 图集作品
            val images = item.optJSONArray("images")
            if (images != null && images.length() > 0) {
                var savedCount = 0
                var lastUri: Uri? = null
                for (i in 0 until images.length()) {
                    val imgObj = images.getJSONObject(i)
                    val urls = imgObj.optJSONArray("url_list") ?: continue
                    if (urls.length() == 0) continue
                    val imgUrl = urls.getString(0)
                    val fileName = "${title}_${String.format("%02d", i + 1)}.jpeg"
                    val uri = saveSingleStreamToDownloads(context, imgUrl, fileName, "image/jpeg")
                    if (uri != null) {
                        savedCount++
                        lastUri = uri
                    }
                    val pct = ((i + 1) * 100) / images.length()
                    onProgress(pct, title, "$pct% · 已存 $savedCount/${images.length()}", coverPath, author)
                }
                return if (savedCount > 0) {
                    Result(true, title, "$savedCount 张图片", lastUri?.toString(), coverPath, author)
                } else {
                    Result(false, title, "图集保存失败", null, coverPath, author)
                }
            }

            // 视频作品：playwm → play，优先尝试 1080p
            val urlList = item.optJSONObject("video")?.optJSONObject("play_addr")?.optJSONArray("url_list")
            if (urlList == null || urlList.length() == 0) {
                return Result(false, title, "未找到视频下载地址", null, coverPath, author)
            }
            val cleanBase = urlList.getString(0).replace("playwm", "play")
            val candidates = mutableListOf<Pair<String, String>>()
            if (cleanBase.contains("ratio=")) {
                candidates.add("1080p" to cleanBase.replace(Regex("ratio=[^&]+"), "ratio=1080p"))
            }
            candidates.add("默认" to cleanBase)

            val fileName = "$title.mp4"
            val tempFile = File(context.cacheDir, "dl_$awemeId.mp4")

            for ((label, candUrl) in candidates) {
                try {
                    val cdnUrl = resolveFinalUrl(candUrl)
                    val size = downloadMultiThread(cdnUrl, tempFile, 8) { pct, _, total, spd ->
                        val msg = if (total > 0) {
                            String.format("%d%% · %.1f MB/s", pct, spd)
                        } else {
                            String.format("%.1f MB/s", spd)
                        }
                        onProgress(pct, title, msg, coverPath, author)
                    }
                    val savedUri = moveFileToDownloads(context, tempFile, fileName, "video/mp4")
                    tempFile.delete()
                    val mb = size / 1048576.0
                    return Result(
                        true,
                        title,
                        String.format("%s · %.1f MB", label, mb),
                        savedUri?.toString(),
                        coverPath,
                        author
                    )
                } catch (_: Exception) {
                    tempFile.delete()
                }
            }
            return Result(false, title, "下载失败，请检查网络或重试", null, coverPath, author)
        } catch (e: Exception) {
            return Result(false, shareUrl, e.message ?: "解析失败")
        }
    }

    private fun downloadMultiThread(
        cdnUrl: String,
        dest: File,
        threads: Int,
        onTick: (pct: Int, done: Long, total: Long, spdMb: Double) -> Unit
    ): Long {
        val probe = openGet(cdnUrl, range = "bytes=0-0")
        probe.connect()
        var total = -1L
        var supportsRange = false
        val cr = probe.getHeaderField("Content-Range")
        if (!cr.isNullOrBlank() && cr.contains("/")) {
            total = cr.substringAfterLast("/").trim().toLongOrNull() ?: -1L
            if (total > 0) supportsRange = true
        }
        if (total <= 0) {
            total = probe.contentLengthLong
            val ar = probe.getHeaderField("Accept-Ranges") ?: ""
            supportsRange = ar.contains("bytes", ignoreCase = true)
        }
        probe.disconnect()

        val t0 = System.currentTimeMillis()
        if (supportsRange && total >= 2L * 1024 * 1024 && threads > 1) {
            val parts = minOf(threads, maxOf(2, (total / (2L * 1024 * 1024)).toInt()))
            val chunk = total / parts
            val raf = RandomAccessFile(dest, "rw")
            raf.setLength(total)
            raf.close()

            val done = AtomicLong(0)
            val lastUi = AtomicLong(0)
            val pool = Executors.newFixedThreadPool(parts)
            val futures = (0 until parts).map { idx ->
                val start = idx * chunk
                val end = if (idx == parts - 1) total - 1 else (idx + 1) * chunk - 1
                pool.submit {
                    val conn = openGet(cdnUrl, range = "bytes=$start-$end")
                    conn.connect()
                    val localRaf = RandomAccessFile(dest, "rw")
                    localRaf.seek(start)
                    conn.inputStream.use { ins ->
                        val buf = ByteArray(64 * 1024)
                        while (true) {
                            val r = ins.read(buf)
                            if (r <= 0) break
                            localRaf.write(buf, 0, r)
                            val cur = done.addAndGet(r.toLong())
                            val now = System.currentTimeMillis()
                            val prev = lastUi.get()
                            if (now - prev >= 180 && lastUi.compareAndSet(prev, now)) {
                                val sec = maxOf(0.1, (now - t0) / 1000.0)
                                val spd = (cur / 1048576.0) / sec
                                val pct = minOf(99, (cur * 100 / total).toInt())
                                onTick(pct, cur, total, spd)
                            }
                        }
                    }
                    localRaf.close()
                    conn.disconnect()
                }
            }
            try {
                futures.forEach { it.get() }
            } finally {
                pool.shutdownNow()
            }
            val sec = maxOf(0.1, (System.currentTimeMillis() - t0) / 1000.0)
            onTick(100, total, total, (total / 1048576.0) / sec)
            return total
        }

        // 单线程回退
        val conn = openGet(cdnUrl)
        conn.connect()
        val len = conn.contentLengthLong
        var cur = 0L
        var lastUi = 0L
        FileOutputStream(dest).use { out ->
            conn.inputStream.use { ins ->
                val buf = ByteArray(64 * 1024)
                while (true) {
                    val r = ins.read(buf)
                    if (r <= 0) break
                    out.write(buf, 0, r)
                    cur += r
                    val now = System.currentTimeMillis()
                    if (now - lastUi >= 180) {
                        lastUi = now
                        val sec = maxOf(0.1, (now - t0) / 1000.0)
                        val spd = (cur / 1048576.0) / sec
                        val pct = if (len > 0) minOf(99, (cur * 100 / len).toInt()) else 0
                        onTick(pct, cur, len, spd)
                    }
                }
            }
        }
        conn.disconnect()
        val sec = maxOf(0.1, (System.currentTimeMillis() - t0) / 1000.0)
        onTick(100, cur, maxOf(cur, len), (cur / 1048576.0) / sec)
        return cur
    }

    private fun saveSingleStreamToDownloads(context: Context, url: String, fileName: String, mime: String): Uri? {
        val tmp = File(context.cacheDir, "img_${System.nanoTime()}")
        return try {
            downloadMultiThread(resolveFinalUrl(url), tmp, 1) { _, _, _, _ -> }
            moveFileToDownloads(context, tmp, fileName, mime)
        } finally {
            tmp.delete()
        }
    }

    private fun moveFileToDownloads(context: Context, src: File, fileName: String, mime: String): Uri? {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, fileName)
                put(MediaStore.Downloads.MIME_TYPE, mime)
                put(MediaStore.Downloads.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/WD40")
                put(MediaStore.Downloads.IS_PENDING, 1)
            }
            val resolver = context.contentResolver
            val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: return null
            resolver.openOutputStream(uri)?.use { out ->
                src.inputStream().use { ins -> ins.copyTo(out) }
            }
            values.clear()
            values.put(MediaStore.Downloads.IS_PENDING, 0)
            resolver.update(uri, values, null, null)
            return uri
        } else {
            val dir = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "WD40")
            dir.mkdirs()
            val out = File(dir, fileName)
            src.copyTo(out, overwrite = true)
            MediaScannerConnection.scanFile(context, arrayOf(out.absolutePath), arrayOf(mime), null)
            return Uri.fromFile(out)
        }
    }
}

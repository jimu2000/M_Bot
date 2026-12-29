/* 对象存储逻辑：Bucket 列表/创建/删除、对象列表/上传/删除 */
(function () {
  "use strict";
  var MBot = window.MBot;
  var I18n = window.MBotI18n;
  function t(key, params) { return I18n ? I18n.t(key, params) : key; }
  var buckets = [];
  var objects = [];
  var currentBucket = null;
  var deleteBucketTarget = null;
  var deleteObjectTarget = null;
  var currentProfile = null;
  var currentRegion = null;
  function scoped(url) { return MBot.withProfile(url, currentProfile, currentRegion); }

  function formatSize(bytes) {
    if (bytes == null || isNaN(bytes)) return "—";
    if (bytes >= 1024 * 1024 * 1024) return (bytes / (1024 * 1024 * 1024)).toFixed(2) + " GB";
    if (bytes >= 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(2) + " MB";
    if (bytes >= 1024) return (bytes / 1024).toFixed(1) + " KB";
    return bytes + " B";
  }

  function showBucketsView() {
    document.getElementById("buckets-view").hidden = false;
    document.getElementById("objects-view").hidden = true;
    currentBucket = null;
  }

  function showObjectsView(bucketName) {
    currentBucket = bucketName;
    document.getElementById("objects-bucket-name").textContent = bucketName;
    document.getElementById("buckets-view").hidden = true;
    document.getElementById("objects-view").hidden = false;
  }

  function renderBuckets() {
    var tbody = document.getElementById("bucket-tbody");
    var empty = document.getElementById("bucket-empty");
    empty.hidden = buckets.length !== 0;
    if (buckets.length === 0) {
      tbody.innerHTML = "";
      return;
    }
    tbody.innerHTML = buckets.map(function (b) {
      var esc = MBot.escapeHtml;
      var access = b["public-access-type"] || b.public_access_type || "—";
      var tier = b["storage-tier"] || b.storage_tier || "—";
      return (
        '<tr data-bucket-name="' + esc(b.name) + '">' +
          "<td><b>" + esc(b.name) + "</b></td>" +
          "<td>" + esc(MBot.formatTime(b["time-created"] || b.time_created)) + "</td>" +
          "<td>" + esc(access) + "</td>" +
          "<td>" + esc(tier) + "</td>" +
          '<td><div class="row-actions">' +
            '<button type="button" class="btn btn-sm" data-act="open">' + esc(t("objectstorage.open")) + "</button>" +
            '<button type="button" class="btn btn-sm btn-danger" data-act="delete">' + esc(t("objectstorage.delete")) + "</button>" +
          "</div></td>" +
        "</tr>"
      );
    }).join("");
  }

  function renderObjects() {
    var tbody = document.getElementById("object-tbody");
    if (objects.length === 0) {
      tbody.innerHTML = '<tr><td colspan="4" style="text-align: center; color: var(--text-muted);">' + MBot.escapeHtml(t("objectstorage.bucket_empty")) + "</td></tr>";
      return;
    }
    tbody.innerHTML = objects.map(function (o) {
      var esc = MBot.escapeHtml;
      return (
        '<tr data-object-name="' + esc(o.name) + '">' +
          "<td><b>" + esc(o.name) + "</b></td>" +
          "<td>" + esc(formatSize(o.size)) + "</td>" +
          "<td>" + esc(MBot.formatTime(o["time-created"] || o.time_created)) + "</td>" +
          '<td><div class="row-actions">' +
            '<button type="button" class="btn btn-sm btn-danger" data-act="delete">' + esc(t("objectstorage.delete")) + "</button>" +
          "</div></td>" +
        "</tr>"
      );
    }).join("");
  }

  async function loadBuckets() {
    try {
      var data = await MBot.api(scoped("/api/objectstorage/buckets"));
      buckets = data.buckets || [];
    } catch (err) {
      document.getElementById("bucket-tbody").innerHTML =
        '<tr><td colspan="5" style="text-align: center; color: var(--danger);">' +
        MBot.escapeHtml(t("objectstorage.load_failed", { error: err.message })) + "</td></tr>";
      return;
    }
    renderBuckets();
  }

  async function loadObjects(bucketName) {
    try {
      var data = await MBot.api(scoped("/api/objectstorage/buckets/" + encodeURIComponent(bucketName) + "/objects"));
      objects = data.objects || [];
    } catch (err) {
      document.getElementById("object-tbody").innerHTML =
        '<tr><td colspan="4" style="text-align: center; color: var(--danger);">' +
        MBot.escapeHtml(t("objectstorage.load_failed", { error: err.message })) + "</td></tr>";
      return;
    }
    renderObjects();
  }

  // Uploads use multipart (MBot.api only sends JSON), so use fetch directly here. 上传用 multipart（MBot.api 只发 JSON），这里直接用 fetch。
  async function uploadFile(bucketName, file, objectName) {
    var formData = new FormData();
    formData.append("file", file);
    if (objectName) formData.append("name", objectName);
    var csrf = await MBot.csrfToken();
    const res = await fetch(scoped("/api/objectstorage/buckets/" + encodeURIComponent(bucketName) + "/objects"), {
      method: "POST",
      credentials: "same-origin",
      body: formData,
      headers: csrf ? { "X-CSRF-Token": csrf } : {},
    });
    var data = null;
    try { data = await res.json(); } catch (e) { /* 忽略解析失败 */ }
    if (res.status === 401) {
      window.location.href = "/login";
      throw new Error(t("objectstorage.not_logged_in"));
    }
    if (!res.ok || (data && data.ok === false)) {
      throw new Error((data && data.error) || t("objectstorage.upload_failed_http", { status: res.status }));
    }
    return data;
  }

  document.addEventListener("DOMContentLoaded", function () {
    var profileSelect = document.getElementById("profile-select");
    var regionSelect = document.getElementById("region-select");
    MBot.fillProfileSelect(profileSelect).then(function (profile) {
      currentProfile = profile;
      currentRegion = MBot.fillRegionSelect(regionSelect, profile);
      loadBuckets();
    }).catch(function () { loadBuckets(); });
    profileSelect.addEventListener("change", function () {
      currentProfile = profileSelect.value;
      MBot.setProfile(currentProfile); MBot.setRegion(null);
      currentRegion = MBot.fillRegionSelect(regionSelect, currentProfile);
      showBucketsView(); loadBuckets();
    });
    regionSelect.addEventListener("change", function () {
      currentRegion = regionSelect.value;
      MBot.setRegion(currentRegion);
      showBucketsView(); loadBuckets();
    });
    // Re-render dynamic text after a language switch (table rows and buttons go through the i18n dictionary). 语言切换后重渲染动态文案（表格与按钮走 i18n 字典）。
    window.addEventListener("mbot-lang-change", function () {
      renderBuckets();
      renderObjects();
    });
    document.getElementById("btn-refresh-buckets").addEventListener("click", function () {
      if (currentBucket) {
        loadObjects(currentBucket);
      } else {
        loadBuckets();
      }
    });
    document.getElementById("btn-new-bucket").addEventListener("click", function () {
      MBot.openModal("create-bucket-modal");
    });
    document.getElementById("btn-back-buckets").addEventListener("click", function () {
      showBucketsView();
      loadBuckets();
    });

    document.getElementById("bucket-tbody").addEventListener("click", function (e) {
      var btn = e.target.closest("[data-act]");
      if (!btn) return;
      var row = btn.closest("[data-bucket-name]");
      var name = row.getAttribute("data-bucket-name");
      if (btn.getAttribute("data-act") === "open") {
        showObjectsView(name);
        loadObjects(name);
      } else if (btn.getAttribute("data-act") === "delete") {
        deleteBucketTarget = name;
        document.getElementById("delete-bucket-name").textContent = name;
        document.getElementById("delete-bucket-empty").checked = false;
        MBot.openModal("delete-bucket-modal");
      }
    });

    document.getElementById("object-tbody").addEventListener("click", function (e) {
      var btn = e.target.closest("[data-act]");
      if (!btn) return;
      var row = btn.closest("[data-object-name]");
      deleteObjectTarget = row.getAttribute("data-object-name");
      document.getElementById("delete-object-name").textContent = deleteObjectTarget;
      MBot.openModal("delete-object-modal");
    });

    document.getElementById("create-bucket-form").addEventListener("submit", async function (e) {
      e.preventDefault();
      var name = document.getElementById("bucket-name").value.trim();
      if (!name) return;
      try {
        await MBot.api(scoped("/api/objectstorage/buckets"), {
          method: "POST",
          body: { name: name },
        });
        MBot.toast(t("objectstorage.bucket_created"), "success");
        MBot.closeModal("create-bucket-modal");
        document.getElementById("create-bucket-form").reset();
        await loadBuckets();
      } catch (err) {
        MBot.toast(t("objectstorage.create_failed", { error: err.message }), "error");
      }
    });

    document.getElementById("btn-confirm-delete-bucket").addEventListener("click", async function () {
      if (!deleteBucketTarget) return;
      var empty = document.getElementById("delete-bucket-empty").checked;
      var url = scoped("/api/objectstorage/buckets/" + encodeURIComponent(deleteBucketTarget) +
        (empty ? "?empty=true" : ""));
      try {
        await MBot.api(url, { method: "DELETE" });
        MBot.toast(t("objectstorage.bucket_deleted"), "success");
        MBot.closeModal("delete-bucket-modal");
        await loadBuckets();
      } catch (err) {
        MBot.toast(t("objectstorage.delete_failed", { error: err.message }), "error");
      }
    });

    document.getElementById("btn-confirm-delete-object").addEventListener("click", async function () {
      if (!currentBucket || !deleteObjectTarget) return;
      try {
        await MBot.api(scoped(
          "/api/objectstorage/buckets/" + encodeURIComponent(currentBucket) +
          "/objects/" + encodeURIComponent(deleteObjectTarget)),
          { method: "DELETE" });
        MBot.toast(t("objectstorage.object_deleted"), "success");
        MBot.closeModal("delete-object-modal");
        await loadObjects(currentBucket);
      } catch (err) {
        MBot.toast(t("objectstorage.delete_failed", { error: err.message }), "error");
      }
    });

    document.getElementById("upload-form").addEventListener("submit", async function (e) {
      e.preventDefault();
      if (!currentBucket) return;
      var fileInput = document.getElementById("upload-file");
      var file = fileInput.files[0];
      if (!file) {
        MBot.toast(t("objectstorage.select_file_first"), "error");
        return;
      }
      var objectName = document.getElementById("upload-name").value.trim();
      var btn = document.getElementById("btn-upload");
      btn.disabled = true;
      btn.textContent = t("objectstorage.uploading");
      try {
        await uploadFile(currentBucket, file, objectName || null);
        MBot.toast(t("objectstorage.upload_success"), "success");
        document.getElementById("upload-form").reset();
        await loadObjects(currentBucket);
      } catch (err) {
        MBot.toast(t("objectstorage.upload_failed", { error: err.message }), "error");
      } finally {
        btn.disabled = false;
        btn.textContent = t("objectstorage.upload");
      }
    });
  });
})();

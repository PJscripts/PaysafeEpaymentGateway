// PaySafe Shared jQuery Utilities

function showToast(message, type = "success") {
    const $toast = $(`<div class="toast toast-${type}"></div>`).text(message);
    $("#toast-container").append($toast);
    setTimeout(() => {
        $toast.fadeOut(300, function () {
            $(this).remove();
        });
    }, 3500);
}

function formatINR(amount) {
    const num = parseFloat(amount || 0);
    return "₹" + num.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function statusBadge(status) {
    const map = {
        CAPTURED: "badge-success",
        APPROVED: "badge-success",
        SETTLED: "badge-success",
        DELIVERED: "badge-success",
        FAILED: "badge-danger",
        SUSPENDED: "badge-danger",
        PENDING_OTP: "badge-warning",
        PENDING: "badge-warning",
        REFUNDED: "badge-info",
        PARTIALLY_REFUNDED: "badge-info"
    };
    const cls = map[(status || "").toUpperCase()] || "badge-info";
    return `<span class="badge ${cls}">${status}</span>`;
}

function apiRequest(url, method = "GET", data = null) {
    return $.ajax({
        url: url,
        method: method,
        contentType: "application/json",
        data: data ? JSON.stringify(data) : null,
        dataType: "json"
    });
}

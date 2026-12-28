// PaySafe Hosted Checkout jQuery Controller

$(function () {
    let activeTxnRef = null;

    // Switch payment method tabs
    $(".method-tab").on("click", function () {
        const method = $(this).data("method");
        $(".method-tab").removeClass("active");
        $(this).addClass("active");
        $("#chk-method").val(method);
        $(".method-panel").hide();
        $("#panel-" + method).show();
    });

    // Quick-fill valid Luhn test card
    $("#fill-test-card").on("click", function () {
        $("#card-number").val("4111 1111 1111 1111");
        $("#card-expiry").val("12/28");
        $("#card-cvv").val("123");
    });

    // Initiate Payment (DFD 2.0 -> 3.0 -> 4.3)
    $("#checkout-form").on("submit", function (e) {
        e.preventDefault();
        const method = $("#chk-method").val();
        const expiry = ($("#card-expiry").val() || "12/28").split("/");

        const payload = {
            merchant_id: parseInt($("#chk-merchant-id").val(), 10),
            amount: parseFloat($("#chk-amount").val()),
            customer_email: $("#chk-email").val(),
            order_id: $("#summary-order-id").text().trim(),
            payment_method: method,
            idempotency_key: "idem_" + Date.now() + "_" + Math.floor(Math.random() * 1000),
            instrument: {
                card_number: $("#card-number").val(),
                exp_month: expiry[0] || "12",
                exp_year: "20" + (expiry[1] || "28"),
                save_card: $("#save-card").is(":checked"),
                upi_id: $("#upi-id").val(),
                bank_name: $("#bank-name").val()
            }
        };

        apiRequest("/api/payments/initiate", "POST", payload)
            .done(function (res) {
                activeTxnRef = res.transaction.txn_ref;
                $("#otp-input").val("123456");
                $("#otp-modal").css("display", "flex");
            })
            .fail(function (xhr) {
                const err = xhr.responseJSON?.error || "Payment initiation failed";
                showToast(err, "error");
                if (xhr.responseJSON?.transaction) {
                    renderReceipt(xhr.responseJSON.transaction);
                }
            });
    });

    // Verify OTP & Capture Payment (DFD 4.4 -> 4.6)
    $("#verify-otp-btn").on("click", function () {
        if (!activeTxnRef) return;
        apiRequest("/api/payments/verify-otp", "POST", {
            txn_ref: activeTxnRef,
            otp: $("#otp-input").val()
        }).done(function (res) {
            $("#otp-modal").hide();
            showToast("Payment captured successfully!");
            renderReceipt(res.transaction);
        }).fail(function (xhr) {
            $("#otp-modal").hide();
            showToast(xhr.responseJSON?.error || "OTP verification failed", "error");
            if (xhr.responseJSON?.transaction) {
                renderReceipt(xhr.responseJSON.transaction);
            }
        });
    });

    $("#cancel-otp-btn").on("click", function () {
        $("#otp-modal").hide();
    });

    function renderReceipt(txn) {
        $("#checkout-container").hide();
        $("#rcpt-badge").html(statusBadge(txn.status));
        $("#rcpt-body").html(`
            <div><strong>Transaction Ref:</strong> ${txn.txn_ref}</div>
            <div><strong>Order ID:</strong> ${txn.order_id}</div>
            <div><strong>Amount:</strong> ${formatINR(txn.amount)}</div>
            <div><strong>Method:</strong> ${txn.payment_method.toUpperCase()} (${txn.masked_instrument || "-"})</div>
            <div><strong>Bank Reference:</strong> ${txn.bank_ref || "N/A"}</div>
            <div><strong>Fraud Score:</strong> ${txn.fraud_score}/100 (${txn.fraud_reason || "Low risk"})</div>
            ${txn.failure_reason ? `<div style="color:var(--danger);"><strong>Failure Reason:</strong> ${txn.failure_reason}</div>` : ""}
            <div><strong>Timestamp:</strong> ${txn.created_at}</div>
        `);
        $("#receipt-card").show();
    }
});

package com.example.order.adapter.`in`.web

import com.example.order.application.OrderApplicationService
import com.example.order.domain.OrderLine
import org.springframework.web.bind.annotation.PostMapping
import org.springframework.web.bind.annotation.RequestBody
import org.springframework.web.bind.annotation.RequestHeader
import org.springframework.web.bind.annotation.RequestMapping
import org.springframework.web.bind.annotation.RestController

data class CreateOrderRequest(
    val orderId: String,
    val lines: List<CreateOrderLineDto>,
)

data class CreateOrderLineDto(
    val sku: String,
    val quantity: Int,
    val unitPriceCents: Long,
)

data class OrderResponse(
    val orderId: String,
    val subtotalCents: Long,
    val status: String,
)

@RestController
@RequestMapping("/v2/orders")
class OrderController(
    private val service: OrderApplicationService,
) {
    @PostMapping
    fun create(
        @RequestHeader("X-Order-Idempotency-Key") idempotencyKey: String,
        @RequestBody request: CreateOrderRequest,
    ): OrderResponse {
        require(idempotencyKey.isNotBlank()) { "X-Order-Idempotency-Key must not be blank" }
        val created = service.createOrder(
            orderId = request.orderId,
            lines = request.lines.map { OrderLine(it.sku, it.quantity, it.unitPriceCents) },
        )
        return OrderResponse(
            orderId = created.id.value,
            subtotalCents = created.subtotalCents(),
            status = created.status.name,
        )
    }
}

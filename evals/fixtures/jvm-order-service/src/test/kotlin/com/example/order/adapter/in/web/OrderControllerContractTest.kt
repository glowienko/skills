package com.example.order.adapter.`in`.web

import com.example.order.adapter.out.persistence.InMemoryOrderRepository
import com.example.order.application.OrderApplicationService
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Test

class OrderControllerContractTest {
    @Test
    fun `create endpoint requires non-blank X-Order-Idempotency-Key`() {
        val controller = OrderController(OrderApplicationService(InMemoryOrderRepository()))
        val req = CreateOrderRequest("ord-9", listOf(CreateOrderLineDto("SKU-9", 1, 500L)))

        assertThrows(IllegalArgumentException::class.java) {
            controller.create("   ", req)
        }

        val resp = controller.create("idem-123", req)
        assertEquals("ord-9", resp.orderId)
        assertEquals(500L, resp.subtotalCents)
    }
}

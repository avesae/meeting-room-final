"""Append the equipment extension, without rewriting the instructor's contract."""

from pathlib import Path

TAGS = """  - name: equipment
    description: Оснащение переговорок
"""

PATHS = """  /resources/{resource_id}/equipment:
    parameters:
      - $ref: "#/components/parameters/ResourceId"
    post:
      tags: [equipment]
      operationId: addRoomEquipment
      summary: Назначить переговорке оборудование
      description: Доступно администратору только для активной переговорки.
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: "#/components/schemas/AddEquipmentRequest"
            example:
              kind: projector
      responses:
        "201":
          description: Оборудование назначено переговорке
          content:
            application/json:
              schema:
                $ref: "#/components/schemas/EquipmentAssignment"
              example:
                resource_id: 1
                kind: projector
        "401":
          $ref: "#/components/responses/Unauthorized"
        "403":
          $ref: "#/components/responses/Forbidden"
        "404":
          $ref: "#/components/responses/NotFound"
        "409":
          description: Переговорка неактивна или оборудование уже назначено
          content:
            application/json:
              schema:
                $ref: "#/components/schemas/ErrorResponse"
              examples:
                duplicate:
                  value:
                    error:
                      code: EQUIPMENT_ALREADY_ASSIGNED
                      message: Это оборудование уже есть
                      details: []
                      request_id: req_8f3a2b1c
                inactive:
                  value:
                    error:
                      code: RESOURCE_INACTIVE
                      message: Нельзя оснастить неактивную переговорку
                      details: []
                      request_id: req_8f3a2b1c
        "422":
          $ref: "#/components/responses/ValidationFailed"

  /equipment/{kind}/resources:
    get:
      tags: [equipment]
      operationId: listRoomsWithEquipment
      summary: Найти активные переговорки с оборудованием
      parameters:
        - name: kind
          in: path
          required: true
          schema:
            $ref: "#/components/schemas/EquipmentKind"
          example: projector
        - $ref: "#/components/parameters/Limit"
        - $ref: "#/components/parameters/Offset"
      responses:
        "200":
          description: Страница списка активных переговорок по типу оборудования
          content:
            application/json:
              schema:
                $ref: "#/components/schemas/ResourceList"
              example:
                data:
                  - id: 1
                    name: "Переговорка 1"
                    capacity: 6
                    is_active: true
                    created_at: "2026-09-01T10:00:00+03:00"
                pagination:
                  total: 1
                  limit: 20
                  offset: 0
                  has_more: false
        "401":
          $ref: "#/components/responses/Unauthorized"
        "422":
          $ref: "#/components/responses/ValidationFailed"

"""

SCHEMAS = """    EquipmentKind:
      type: string
      enum: [projector, whiteboard, video_conference]
      description: Тип оборудования, например проектор, доска или ВКС.

    AddEquipmentRequest:
      type: object
      required: [kind]
      additionalProperties: false
      properties:
        kind:
          $ref: "#/components/schemas/EquipmentKind"

    EquipmentAssignment:
      type: object
      required: [resource_id, kind]
      properties:
        resource_id:
          type: integer
          format: int64
        kind:
          $ref: "#/components/schemas/EquipmentKind"

"""


def augment(text: str) -> str:
    if "operationId: addRoomEquipment" in text:
        return text
    for anchor, extension in (
        ("\npaths:\n", TAGS),
        ("\ncomponents:\n", PATHS),
        ("\n  responses:\n", SCHEMAS),
    ):
        if text.count(anchor) != 1:
            raise ValueError(f"Не найден однозначный раздел {anchor.strip()!r}")
        text = text.replace(anchor, "\n" + extension + anchor)
    return text


if __name__ == "__main__":
    path = Path(__file__).with_name("openapi.yaml")
    original = path.read_text(encoding="utf-8")
    new_contract = augment(original)
    if new_contract != original:
        path.write_text(new_contract, encoding="utf-8")

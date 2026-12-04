"""Page-number pagination in the project's list shape (ARCHITECTURE.md section 10):

{"data": [...], "meta": {"total": int, "page": int, "page_size": int}}
"""

from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response


class StandardPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100

    def get_paginated_response(self, data) -> Response:
        response = Response(
            {
                "data": data,
                "meta": {
                    "total": self.page.paginator.count,
                    "page": self.page.number,
                    "page_size": self.get_page_size(self.request),
                },
            }
        )
        response.enveloped = True
        return response

    def get_paginated_response_schema(self, schema: dict) -> dict:
        return {"type": "object", "properties": {"data": schema, "meta": {"type": "object"}}}

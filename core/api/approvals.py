"""What is waiting for me, and my decision."""
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from core.approvals import services as approvals
from core.approvals.models import ApprovalRequest

from .utils import person_name


class Decision(serializers.Serializer):
    decision = serializers.ChoiceField(choices=["approve", "reject", "return"])
    reason = serializers.CharField(required=False, allow_blank=True, default="", max_length=1000)


class Inbox(APIView):
    def get(self, request):
        items = []
        for row in approvals.waiting_for(request.user):
            item = row.step.request
            items.append({
                "id": str(item.pk),
                "type": item.request_type,
                "requester": person_name(item.requester),
                "employee_number": item.requester.employee_number,
                "due_at": row.step.due_at,
                **approvals.summary(item),
            })
        return Response(items)


class Decide(APIView):
    def post(self, request, pk):
        data = Decision(data=request.data)
        data.is_valid(raise_exception=True)
        approvals.act(request=ApprovalRequest.objects.get(pk=pk), by=request.user,
                      **data.validated_data)
        return Response(status=204)

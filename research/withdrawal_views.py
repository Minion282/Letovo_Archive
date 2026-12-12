from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .access import can_request_withdrawal, private_works
from .models import Work, WithdrawalRequest
from .services import decide_withdrawal_request, request_withdrawal
from .views import require_configured


class WithdrawalRequestForm(forms.Form):
    reason = forms.CharField(label='Причина (необязательно)', required=False, max_length=5000, widget=forms.Textarea(attrs={'rows': 4}))


@login_required
@require_http_methods(['GET', 'POST'])
def create_request(request, pk):
    require_configured()
    work = get_object_or_404(private_works(request.user), pk=pk)
    if not can_request_withdrawal(request.user, work):
        raise Http404
    form = WithdrawalRequestForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        created = request_withdrawal(request.user, pk, form.cleaned_data['reason'])
        if created:
            messages.success(request, 'Запрос отправлен куратору. Работа пока остаётся опубликованной.')
        else:
            messages.info(request, 'Запрос уже ожидает решения куратора.')
        return redirect('research:detail', pk=pk)
    if request.method == 'GET' and work.withdrawal_requests.filter(status=WithdrawalRequest.Status.PENDING).exists():
        return redirect('research:detail', pk=pk)
    return render(request, 'research/withdrawal_request.html', {'form': form, 'work': work})


@login_required
@require_safe
def queue(request):
    require_configured()
    if request.user.role != 'CURATOR' or not request.user.is_active:
        raise Http404
    pending = WithdrawalRequest.objects.filter(
        status=WithdrawalRequest.Status.PENDING, work__status=Work.Status.PUBLISHED,
    ).select_related('work__published_version', 'work__owner', 'work__division')
    page = Paginator(pending, 12).get_page(request.GET.get('page'))
    return render(request, 'research/withdrawal_requests.html', {'page_obj': page})


@login_required
@require_POST
def decide(request, pk, request_pk):
    require_configured()
    if request.user.role != 'CURATOR' or not request.user.is_active:
        raise Http404
    action = request.POST.get('action')
    try:
        decide_withdrawal_request(request.user, pk, request_pk, action)
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
    else:
        messages.success(request, 'Работа снята с публикации.' if action == 'approve' else 'Запрос отклонён. Работа остаётся опубликованной.')
    return redirect('research:withdrawal_requests')

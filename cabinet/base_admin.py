from urllib.parse import urlencode

import django
from django import forms
from django.contrib import admin, messages
from django.contrib.admin import helpers
from django.contrib.admin.options import IncorrectLookupParameters
from django.contrib.admin.views.main import SEARCH_VAR
from django.contrib.auth import get_permission_codename
from django.core.exceptions import FieldDoesNotExist, PermissionDenied, ValidationError
from django.db import router, transaction
from django.db.models import Count, Q
from django.http import Http404, HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import path, re_path, reverse
from django.utils.functional import cached_property
from django.utils.html import escape, format_html, format_html_join, mark_safe
from django.utils.text import capfirst
from django.utils.translation import gettext_lazy as _, ngettext

from cabinet.models import Folder


class FolderListFilter(admin.RelatedFieldListFilter):
    """
    Filters are hidden in the file changelist; this filter is only responsible
    for filtering files by folders.
    """

    def has_output(self):
        return True

    def queryset(self, request, queryset):
        folder_id = self.used_parameters.get("folder__id__exact")
        if folder_id:
            if django.VERSION > (5,):
                folder_id = folder_id[-1]
            try:
                folder_id = Folder._meta.pk.to_python(folder_id)
            except ValidationError as e:
                raise IncorrectLookupParameters(e) from e

        if request.GET.get(SEARCH_VAR):
            if folder_id:
                return queryset.filter(
                    folder__in=Folder.objects.descendants(
                        folder_id, include_self=True
                    ).values("id")
                )
            return queryset

        if folder_id:
            return queryset.filter(folder=folder_id)
        else:
            return queryset.none()  # No files in root folder, never.


class FileTypeFilter(admin.SimpleListFilter):
    parameter_name = "file_type"
    title = _("file type")

    def lookups(self, request, model_admin):
        return [
            (row["file_field"], row["verbose_name"])
            for row in model_admin.model._file_mixin_fieldsets
        ]

    def queryset(self, request, queryset):
        if self.value() in {value for value, _label in self.lookup_choices}:
            return queryset.exclude(**{self.value(): ""})
        return queryset


class FolderForm(forms.ModelForm):
    class Meta:
        model = Folder
        fields = ("parent", "name")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["_delete_folder"] = forms.BooleanField(
                required=False,
                label=_("Delete this folder"),
                help_text=_("The folder will not be deleted if it contains files."),
            )


def build_folder_tree(queryset, *, open_ids=(), has_children=()):
    """
    Return the root nodes of the folder tree, each a dict with ``folder``,
    ``children``, ``open`` and ``lazy`` keys. Folders whose parent isn't part
    of the queryset become roots themselves. Folders in ``has_children`` are
    expandable even if their children aren't part of the queryset; the
    children are loaded when expanding the folder.
    """
    nodes_by_id = {}
    roots = []
    for folder in queryset.with_tree_fields().order_siblings_by("name"):
        node = {
            "folder": folder,
            "children": [],
            "open": folder.pk in open_ids,
            "lazy": folder.pk in has_children,
        }
        nodes_by_id[folder.pk] = node
        if folder.parent_id and folder.parent_id in nodes_by_id:
            nodes_by_id[folder.parent_id]["children"].append(node)
        else:
            roots.append(node)
    return roots


def render_folder_tree_nodes(roots, render_label):
    def render_node(node):
        label = render_label(node["folder"])
        if node["children"]:
            open_attr = mark_safe(" open") if node["open"] else ""
            children_html = mark_safe("".join(render_node(c) for c in node["children"]))
            return format_html(
                "<li><details{}><summary>{}</summary><ul>{}</ul></details></li>",
                open_attr,
                label,
                children_html,
            )
        if node["lazy"]:
            return format_html(
                "<li><details data-cabinet-lazy><summary>{}</summary><ul></ul>"
                "</details></li>",
                label,
            )
        return format_html('<li class="leaf">{}</li>', label)

    return mark_safe("".join(render_node(node) for node in roots))


def render_folder_tree(roots, render_label):
    return format_html(
        '<ul class="cabinet-folder-tree">{}</ul>',
        render_folder_tree_nodes(roots, render_label),
    )


class FolderTreeWidget(forms.Widget):
    """
    Widget that renders a folder tree as a collapsible structure using
    HTML <details>/<summary> elements with radio buttons.

    The folders in ``open_ids`` (and their ancestors) will be expanded
    initially; the folder matching the initial value will be pre-selected.
    """

    def __init__(self, queryset, open_ids=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._queryset = queryset
        self.open_ids = set(open_ids or [])

    def value_from_datadict(self, data, files, name):
        return data.get(name)

    def render(self, name, value, attrs=None, renderer=None):
        roots = build_folder_tree(self._queryset, open_ids=self.open_ids)

        def render_label(folder):
            is_selected = value is not None and str(folder.pk) == str(value)
            checked = mark_safe(" checked") if is_selected else ""
            return format_html(
                '<label><input type="radio" name="{}" value="{}"{}/> {}</label>',
                name,
                folder.pk,
                checked,
                folder.name,
            )

        return render_folder_tree(roots, render_label)


class SelectFolderForm(forms.Form):
    def __init__(self, *args, **kwargs):
        files = kwargs.pop("files")
        folders = kwargs.pop("folders", None)
        if folders is None:
            folders = Folder.objects.all()
        super().__init__(*args, **kwargs)

        self.fields["files"] = forms.ModelMultipleChoiceField(
            queryset=files,
            label=capfirst(_("files")),
            initial=[f.id for f in files],
            widget=forms.CheckboxSelectMultiple,
        )

        open_ids = set(
            files[0].folder.ancestors(include_self=True).values_list("pk", flat=True)
        )
        self.fields["folder"] = forms.ModelChoiceField(
            queryset=folders,
            label=capfirst(_("folder")),
            widget=FolderTreeWidget(
                queryset=folders,
                open_ids=open_ids,
            ),
            empty_label=None,
            initial=files[0].folder.pk,
        )


def cabinet_querystring(request, **kwargs):
    values = {
        key: value
        for key, value in request.GET.items()
        if key not in {"folder__id__exact", "p"}
    }
    values.update(kwargs)
    return urlencode(sorted(values.items()))


class FolderAdminMixin(admin.ModelAdmin):
    def get_urls(self):
        return [
            path(
                "folder/add/",
                self.admin_site.admin_view(self.folder_add),
                name="cabinet_folder_add",
            ),
            path(
                "folder/select/",
                self.admin_site.admin_view(self.folder_select),
                name="cabinet_folder_select",
            ),
            re_path(
                r"^folder/(.+)/$",
                self.admin_site.admin_view(self.folder_change),
                name="cabinet_folder_change",
            ),
        ] + super().get_urls()

    def get_folder_queryset(self, request):
        """
        Return the folders which may be used: the queryset of the folder admin
        if there is one, all folders otherwise
        """
        folder_admin = self.admin_site._registry.get(Folder)
        if folder_admin is not None:
            return folder_admin.get_queryset(request)
        return Folder._default_manager.all()

    def has_folder_permission(self, request, action):
        opts = Folder._meta
        codename = get_permission_codename(action, opts)
        return request.user.has_perm(f"{opts.app_label}.{codename}")

    def folder_add(self, request):
        with transaction.atomic(using=router.db_for_write(self.model)):
            return self._folder_form(
                request, {"initial": {"parent": request.GET.get("parent")}}
            )

    def folder_change(self, request, object_id):
        try:
            folder = get_object_or_404(self.get_folder_queryset(request), pk=object_id)
        except (ValueError, ValidationError) as exc:
            raise Http404 from exc
        with transaction.atomic(using=router.db_for_write(self.model)):
            return self._folder_form(request, {"instance": folder})

    def _folder_form(self, request, kw):
        original = kw.get("instance")
        add = not original

        if add:
            if not self.has_folder_permission(request, "add"):
                raise PermissionDenied
        else:
            if not self.has_folder_permission(request, "change"):
                raise PermissionDenied

        if request.method == "POST":
            form = FolderForm(request.POST, **kw)
            form.fields["parent"].queryset = self.get_folder_queryset(request)
            if form.is_valid():
                if original and form.cleaned_data.get("_delete_folder"):
                    return self._folder_form_delete(request, original)

                folder = form.save()
                if original:
                    self.message_user(
                        request,
                        _('The folder "%s" was changed successfully.') % (folder,),
                        messages.SUCCESS,
                    )
                    return self.redirect_to_folder(request, folder.parent_id)

                else:
                    self.message_user(
                        request,
                        _('The folder "%s" was added successfully.') % (folder,),
                        messages.SUCCESS,
                    )
                    return self.redirect_to_folder(request, folder.id)

        else:
            form = FolderForm(**kw)
            form.fields["parent"].queryset = self.get_folder_queryset(request)

        admin_form = helpers.AdminForm(
            form,
            [[None, {"fields": list(form.fields.keys())}]],
            {},
            (),
            model_admin=self,
        )

        # render_change_form sets request.current_app
        response = self.render_change_form(
            request,
            dict(
                self.admin_site.each_context(request),
                title=(_("Add %s") if add else _("Change %s"))
                % Folder._meta.verbose_name,
                adminform=admin_form,
                inline_admin_formsets=[],
                object_id=original.pk if original else None,
                original=original,
                is_popup=False,
                media=self.media + admin_form.media,
                errors=helpers.AdminErrorList(form, []),
                preserve_filters=self.get_preserved_filters(request),
                cabinet={"querystring": cabinet_querystring(request)},
            ),
            add=add,
            change=not add,
            form_url=request.get_full_path(),
            obj=original,
        )
        response.template_name = [
            "admin/cabinet/folder/change_form.html",
            "admin/change_form.html",
        ]
        return response

    def _folder_form_delete(self, request, obj):
        if not self.has_folder_permission(request, "delete"):
            raise PermissionDenied

        # Populate deleted_objects, a data structure of all related objects
        # that will also be deleted.
        (
            _deleted_objects,
            _model_count,
            perms_needed,
            protected,
        ) = self.get_deleted_objects([obj], request)

        if perms_needed:
            self.message_user(
                request,
                _(
                    "You do not have the necessary permissions to delete the %(type)s '%(name)s'"
                )
                % {
                    "type": obj._meta.verbose_name,
                    "name": obj,
                },
                messages.ERROR,
            )

        elif protected:
            related = format_html_join(", ", "{}", ((p,) for p in protected[:10]))
            if len(protected) > 10:
                related += ", ..."

            self.message_user(
                request,
                mark_safe(
                    escape(
                        _(
                            "Cannot delete the %(type)s '%(name)s' because it is protected by related objects: %(related)s"
                        )
                    )
                    % {
                        "type": escape(obj._meta.verbose_name),
                        "name": escape(obj),
                        "related": related,
                    }
                ),
                messages.ERROR,
            )

        else:
            obj.delete()
            self.message_user(
                request,
                _('The folder "%s" was deleted successfully.') % obj,
                messages.SUCCESS,
            )

        return self.redirect_to_folder(request, obj.parent_id)

    def redirect_to_folder(self, request, folder_id):
        info = self.model._meta.app_label, self.model._meta.model_name
        url = reverse(
            "admin:{}_{}_changelist".format(*info), current_app=self.admin_site.name
        )
        querydict = [
            (key, value)
            for key, value in request.GET.items()
            if key not in {"files", "folder__id__exact", "p", "parent"}
        ]
        if folder_id:
            querydict.append(("folder__id__exact", folder_id))
        return HttpResponseRedirect(
            "{}{}{}".format(url, "?" if querydict else "", urlencode(sorted(querydict)))
        )

    @admin.action(description=_("Move files to folder"), permissions=["change"])
    def move_to_folder(self, request, queryset):
        params = sorted(("files", item.id) for item in queryset)
        return HttpResponseRedirect(
            "{}?{}".format(
                reverse(
                    "admin:cabinet_folder_select", current_app=self.admin_site.name
                ),
                urlencode(sorted(params)),
            )
        )

    def folder_select(self, request):
        if not self.has_change_permission(request):
            raise PermissionDenied

        try:
            files = self.get_queryset(request).filter(
                pk__in=(request.POST.getlist("files") or request.GET.getlist("files"))
            )
            has_files = files.exists()
        except (ValueError, ValidationError):
            has_files = False
        if not has_files:
            return self.redirect_to_folder(request, None)

        form = SelectFolderForm(
            request.POST if request.method == "POST" else None,
            files=files,
            folders=self.get_folder_queryset(request),
        )

        if form.is_valid():
            folder = form.cleaned_data["folder"]
            form.cleaned_data["files"].update(folder=folder)
            self.message_user(request, _("The files have been successfully moved."))
            return self.redirect_to_folder(request, folder.id)

        admin_form = helpers.AdminForm(
            form,
            [[None, {"fields": list(form.fields.keys())}]],
            {},
            (),
            model_admin=self,
        )

        response = self.render_change_form(
            request,
            dict(
                self.admin_site.each_context(request),
                title=_("Move files to folder"),
                adminform=admin_form,
                inline_admin_formsets=[],
                object_id=None,
                original=None,
                is_popup=False,
                media=self.media + admin_form.media,
                errors=helpers.AdminErrorList(form, []),
                preserve_filters=self.get_preserved_filters(request),
                cabinet={"querystring": cabinet_querystring(request)},
            ),
            add=False,
            change=False,
            form_url=request.get_full_path(),
            obj=None,
        )
        response.template_name = [
            "admin/cabinet/folder/change_form.html",
            "admin/change_form.html",
        ]
        return response


class IgnoreChangedDataErrorsForm(forms.ModelForm):
    """
    Ignore ``OSError`` exceptions when listing changed fields.

    Admin's construct_change_message runs after OverwriteMixin.save()
    and crashes when files are already gone. Simply ignore this;
    it makes admin log messages look less nice than they should, but
    we do not care too much.
    """

    @cached_property
    def changed_data(self):
        try:
            return super().changed_data
        except OSError:
            return []


class UploadForm(forms.Form):
    folder = forms.ModelChoiceField(queryset=Folder.objects.all())
    file = forms.FileField()


class MoveForm(forms.Form):
    folder = forms.ModelChoiceField(queryset=Folder.objects.all())

    def __init__(self, *args, files, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["files"] = forms.ModelMultipleChoiceField(queryset=files)


class FileAdminBase(FolderAdminMixin):
    actions = ["move_to_folder"]
    form = IgnoreChangedDataErrorsForm
    list_filter = [("folder", FolderListFilter), FileTypeFilter]
    search_fields = ("file_name",)

    # Useful when swapping the file model
    change_form_template = "admin/cabinet/file/change_form.html"
    change_list_template = "admin/cabinet/file/change_list.html"

    class Media:
        css = {"all": ("cabinet/cabinet.css",)}
        js = ["admin/js/jquery.init.js", "cabinet/cabinet.js"]

    def get_urls(self):
        return [
            path(
                "upload/",
                self.admin_site.admin_view(self.upload),
                name="cabinet_upload",
            ),
            path(
                "move/",
                self.admin_site.admin_view(self.move),
                name="cabinet_move",
            ),
            path(
                "folder-tree/",
                self.admin_site.admin_view(self.folder_tree_view),
                name="cabinet_folder_tree",
            ),
        ] + super().get_urls()

    def get_search_results(self, request, queryset, search_term):
        results, may_have_duplicates = super().get_search_results(
            request, queryset, search_term
        )
        search_term = search_term.strip()
        if search_term.isdecimal():
            results |= queryset.filter(pk=int(search_term))
        return results, may_have_duplicates

    def folders_annotate_counts(self, folders, request=None):
        """
        Add direct subfolders and files counts to an iterable of folders. Only
        the subfolders and files the user may see are counted if ``request``
        is given.

        Recursive traversal and summation isn't implemented as adjacency
        list-based tree traversal without common table expressions is
        expensive. We want to stay compatible even with stupid database
        engines!
        """
        if request is None:
            subfolders = Folder._default_manager.all()
            files = self.model._default_manager.all()
        else:
            subfolders = self.get_folder_queryset(request)
            files = self.get_queryset(request)

        num_subfolders = dict(
            subfolders.order_by()
            .filter(parent__in=folders)
            .values("parent")
            .annotate(Count("id"))
            .values_list("parent", "id__count")
        )

        num_files = dict(
            files.order_by()
            .filter(folder__in=folders)
            .values("folder")
            .annotate(Count("id"))
            .values_list("folder", "id__count")
        )

        for f in folders:
            f.num_subfolders = num_subfolders.get(f.id, 0)
            f.num_files = num_files.get(f.id, 0)

        return folders

    def get_folder_tree_queryset(self, request, folder):
        """
        Return the folders shown in the tree next to the file list, or
        ``None`` to hide the tree. ``folder`` is the current folder or
        ``None`` in the root folder.
        """
        return self.get_folder_queryset(request)

    def _folder_tree_nodes(self, request, queryset, visible, *, ancestors=()):
        """
        Return the tree nodes for the ``visible`` folders and a function
        rendering their labels. Folders with children outside ``visible``
        are expandable; their children are loaded when expanding them.
        """
        querystring = cabinet_querystring(request)
        open_ids = {node.pk for node in ancestors}
        current = ancestors[-1].pk if ancestors else None
        has_children = set(
            queryset.filter(
                parent__in=list(visible.values_list("pk", flat=True))
            ).values_list("parent", flat=True)
        )

        def render_label(node):
            return format_html(
                '<a href="?{}" data-cabinet-folder="{}"{}>{}</a>',
                f"{querystring}&folder__id__exact={node.pk}".lstrip("&"),
                node.pk,
                mark_safe(' class="current"') if node.pk == current else "",
                node.name,
            )

        roots = build_folder_tree(visible, open_ids=open_ids, has_children=has_children)
        return roots, render_label

    def folder_tree(self, request, folder):
        queryset = self.get_folder_tree_queryset(request, folder)
        if queryset is None:
            return None

        ancestors = list(folder.ancestors(include_self=True)) if folder else []
        visible = queryset.filter(Q(parent__isnull=True) | Q(parent__in=ancestors))
        roots, render_label = self._folder_tree_nodes(
            request, queryset, visible, ancestors=ancestors
        )
        # Show the root folder containing the current folder first
        if ancestors:
            roots.sort(key=lambda node: node["folder"].pk != ancestors[0].pk)
        return format_html(
            '<ul class="cabinet-folder-tree"><li class="leaf"><a href="?{}"{}>{}</a>'
            "</li>{}</ul>",
            cabinet_querystring(request),
            mark_safe(' class="current"') if folder is None else "",
            _("Root folder"),
            render_folder_tree_nodes(roots, render_label),
        )

    def favorites_cookie_name(self, request):
        return f"cabinet_favorites_{request.user.pk}"

    def favorite_folders(self, request, queryset):
        """
        Return the favorite folders stored in a cookie in the order they were
        added, with their full path as label. Folders which do not exist or
        are not in ``queryset`` are ignored.
        """
        ids = []
        cookie = request.COOKIES.get(self.favorites_cookie_name(request), "")
        for value in cookie.split("."):
            if value.isdigit() and int(value) not in ids:
                ids.append(int(value))
        if not ids:
            return []

        folders = {
            folder.pk: folder
            for folder in queryset.with_tree_fields().filter(pk__in=ids)
        }
        names = dict(
            Folder.objects.filter(
                pk__in={pk for folder in folders.values() for pk in folder.tree_path}
            ).values_list("pk", "name")
        )
        return [
            {
                "folder": folders[pk],
                "path": " / ".join(names[part] for part in folders[pk].tree_path),
            }
            for pk in ids
            if pk in folders
        ]

    def folder_tree_view(self, request):
        """
        Return the subfolders of a folder in the tree as HTML list items
        """
        if not self.has_view_or_change_permission(request):
            raise PermissionDenied
        try:
            folder = self.get_folder_queryset(request).get(
                pk=request.GET.get("folder__id__exact")
            )
        except (Folder.DoesNotExist, ValueError, ValidationError) as exc:
            raise Http404 from exc
        queryset = self.get_folder_tree_queryset(request, folder)
        if queryset is None:
            raise Http404
        roots, render_label = self._folder_tree_nodes(
            request, queryset, queryset.filter(parent=folder)
        )
        return HttpResponse(render_folder_tree_nodes(roots, render_label))

    def changelist_view(self, request, extra_context=None):
        folder__id__exact = request.GET.get("folder__id__exact")
        if folder__id__exact == "last":
            kw = {}
            if request.COOKIES.get("cabinet_folder"):
                kw["folder__id__exact"] = request.COOKIES["cabinet_folder"]
            return HttpResponseRedirect(f"?{cabinet_querystring(request, **kw)}")

        cabinet_context = {
            # Keep query params except those in the set below when changing
            # folders
            "querystring": cabinet_querystring(request)
        }

        folder = None

        # Never filter by folder if searching
        if not request.GET.get(SEARCH_VAR):
            if folder__id__exact:
                try:
                    folder = self.get_folder_queryset(request).get(pk=folder__id__exact)
                except (Folder.DoesNotExist, ValueError):
                    return HttpResponseRedirect("?e=1")

            cabinet_context.update(
                {
                    "folder": folder,
                    "folder_children": self.folders_annotate_counts(
                        self.get_folder_queryset(request).filter(parent=folder),
                        request=request,
                    ),
                    "folder_tree": self.folder_tree(request, folder),
                }
            )
            if cabinet_context["folder_tree"] is not None:
                tree_queryset = self.get_folder_tree_queryset(request, folder)
                favorites = self.favorite_folders(request, tree_queryset)
                favorite_ids = {f["folder"].pk for f in favorites}
                for f in cabinet_context["folder_children"]:
                    f.is_favorite = f.pk in favorite_ids
                cabinet_context.update(
                    {
                        "favorites": favorites,
                        "favorites_cookie": self.favorites_cookie_name(request),
                        "is_favorite": folder is not None and folder.pk in favorite_ids,
                        # Favorites are restricted to the folders in the tree
                        "favorite_candidates": set(
                            tree_queryset.filter(parent=folder).values_list(
                                "pk", flat=True
                            )
                        ),
                    }
                )

        extra_context_cabinet = {
            "cabinet": cabinet_context,
            "title": folder or _("Root folder"),
        }
        if extra_context:
            extra_context_cabinet.update(extra_context)
        response = super().changelist_view(
            request,
            extra_context=extra_context_cabinet,
        )
        response.set_cookie("cabinet_folder", folder.pk if folder else "")
        return response

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "folder" and db_field.related_model is Folder:
            kwargs.setdefault("queryset", self.get_folder_queryset(request))
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def add_view(self, request, form_url="", extra_context=None):
        extra_context = extra_context or {}
        if request.GET.get("folder"):
            try:
                folder = (
                    self.get_folder_queryset(request)
                    .filter(pk=request.GET["folder"])
                    .first()
                )
            except (ValueError, ValidationError):
                folder = None
            extra_context["cabinet"] = {"folder": folder}

        return self.changeform_view(
            request, None, request.get_full_path(), extra_context
        )

    def _add_folder_if_redirect(self, response, folder_id):
        # Keep the folder preset when redirecting. This sometimes adds the
        # folder variable twice (once to preserved_filters and once separately
        # but this is at most ugly and not a real problem)
        if response.status_code == 302 and folder_id:
            response["Location"] += "{}folder__id__exact={}".format(
                "&" if "?" in response["Location"] else "?", folder_id
            )
        return response

    def response_add(self, request, obj, *args, **kwargs):
        return self._add_folder_if_redirect(
            super().response_add(request, obj, *args, **kwargs), obj.folder_id
        )

    def response_change(self, request, obj, *args, **kwargs):
        return self._add_folder_if_redirect(
            super().response_change(request, obj, *args, **kwargs), obj.folder_id
        )

    def upload(self, request):
        if request.method != "POST":
            return self.redirect_to_folder(request, None)
        if not self.has_add_permission(request):
            raise PermissionDenied
        form = UploadForm(request.POST, request.FILES)
        form.fields["folder"].queryset = self.get_folder_queryset(request)
        if not form.is_valid():
            return JsonResponse({"success": False}, status=400)

        f = self.model(folder=form.cleaned_data["folder"])
        f.file = form.cleaned_data["file"]
        f.save()

        return JsonResponse({"success": True, "pk": f.pk, "name": str(f)})

    def move(self, request):
        if request.method != "POST":
            return self.redirect_to_folder(request, None)
        if not self.has_change_permission(request):
            raise PermissionDenied
        form = MoveForm(request.POST, files=self.get_queryset(request))
        form.fields["folder"].queryset = self.get_folder_queryset(request)
        if not form.is_valid():
            return JsonResponse({"success": False}, status=400)

        folder = form.cleaned_data["folder"]
        files = form.cleaned_data["files"]
        # Remember where the files came from so that the move can be undone
        undo = {}
        for pk, folder_id in files.values_list("pk", "folder_id"):
            undo.setdefault(folder_id, []).append(pk)
        count = files.update(folder=folder)
        self.message_user(
            request,
            ngettext(
                'Moved %(count)s file to "%(folder)s".',
                'Moved %(count)s files to "%(folder)s".',
                count,
            )
            % {"count": count, "folder": folder},
            extra_tags="cabinet-move",
        )
        return JsonResponse(
            {
                "success": True,
                "count": count,
                "undo": [
                    {"folder": folder_id, "files": sorted(pks)}
                    for folder_id, pks in sorted(undo.items())
                ],
            }
        )

    top_fields = ["folder", "caption", "copyright"]
    advanced_fields = ["_overwrite"]

    def get_fieldsets(self, request, obj=None):
        def exists(field):
            try:
                self.model._meta.get_field(field)
            except FieldDoesNotExist:
                return False
            return True

        fieldsets = [
            (None, {"fields": [field for field in self.top_fields if exists(field)]})
        ]
        for row in self.model._file_mixin_fieldsets:
            if getattr(obj, row["file_field"], None):
                fieldsets[0][1]["fields"].extend(row["fields"])
            else:
                fieldsets.append(
                    (
                        row["verbose_name"],
                        {
                            "fields": row["fields"],
                            "classes": ["collapse"] if obj else [],
                        },
                    )
                )

        advanced = [field for field in self.advanced_fields if exists(field)]
        if advanced:
            fieldsets.append((_("Advanced"), {"fields": advanced}))
        return fieldsets

import html
import io
import itertools
import json
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import django
from django import forms
from django.conf import settings
from django.contrib import admin
from django.contrib.auth.models import User
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.test import Client, TestCase
from django.test.utils import isolate_apps, override_settings
from django.urls import reverse

from cabinet.admin import FileAdmin
from cabinet.base import AbstractFile, DownloadMixin, determine_accept_file_functions
from cabinet.models import File, Folder, get_file_model
from testapp.models import Stuff


def paginator(*, files):
    if django.VERSION < (6,):
        return f'<p class="paginator"> {files} file{"" if files == 1 else "s"} </p>'
    return f'<nav class="paginator" aria-labelledby="pagination"> <h2 id="pagination" class="visually-hidden">Pagination files</h2> {files} file{"" if files == 1 else "s"} </nav>'


@contextmanager
def hidden_folders(*folders):
    """
    Register a folder admin whose queryset doesn't contain ``folders``. The
    admin has no URLs, so it doesn't allow anything else.
    """

    @admin.register(Folder)
    class FolderAdmin(admin.ModelAdmin):
        def has_permission(self, request, obj=None):
            return False

        has_view_permission = has_add_permission = has_permission
        has_change_permission = has_delete_permission = has_permission
        has_module_permission = has_permission

        def get_queryset(self, request):
            return (
                super()
                .get_queryset(request)
                .exclude(pk__in=[folder.pk for folder in folders])
            )

    try:
        yield
    finally:
        admin.site.unregister(Folder)


def hidden_files(*files):
    """
    Patch the file admin's queryset to not contain ``files``
    """
    get_queryset = FileAdmin.get_queryset
    return patch.object(
        FileAdmin,
        "get_queryset",
        lambda self, request: get_queryset(self, request).exclude(
            pk__in=[file.pk for file in files]
        ),
    )


class CabinetTestCase(TestCase):
    def setUp(self):
        self.user = User(username="test", is_staff=True, is_superuser=True)
        self.user.set_password("test")
        self.user.save()
        self.image1_path = os.path.join(settings.BASE_DIR, "image.png")
        self.image2_path = os.path.join(settings.BASE_DIR, "image-neg.png")
        if os.path.exists(settings.MEDIA_ROOT):
            shutil.rmtree(settings.MEDIA_ROOT)

    def login(self):
        client = Client()
        client.login(username="test", password="test")
        return client

    def assertNoMediaFiles(self):
        File.objects.all().delete()
        files = list(
            itertools.chain.from_iterable(i[2] for i in os.walk(settings.MEDIA_ROOT))
        )
        self.assertEqual(files, [])

    def test_cabinet_folders(self):
        c = self.login()

        response = c.get("/admin/cabinet/file/")
        self.assertContains(
            response, '<script type="text/template" id="cabinet-result-list">', 1
        )
        self.assertContains(
            response, '<script type="text/template" id="cabinet-folder-list">', 1
        )
        self.assertContains(
            response,
            """
<a href="/admin/cabinet/file/folder/add/?&amp;parent=" class="addlink">
    Add folder
</a>
            """,
            html=True,
        )
        self.assertNotContains(response, "Add file")

        response = c.get("/admin/cabinet/file/folder/add/")
        self.assertContains(response, "Add folder")
        self.assertNotContains(response, "_delete_folder")

        response = c.post("/admin/cabinet/file/folder/add/", {"name": "Test 1"})
        folder = Folder.objects.get()
        self.assertRedirects(
            response, "/admin/cabinet/file/?folder__id__exact=%s" % folder.id
        )

        response = c.get("/admin/cabinet/file/folder/%s/" % folder.id)
        self.assertContains(response, "_delete_folder")

        file = File(folder=folder)
        content = ContentFile("Hello")
        file.download_file.save("hello.txt", content)

        response = c.post(
            "/admin/cabinet/file/folder/%s/" % folder.id,
            {"name": folder.name, "_delete_folder": True},
        )
        self.assertRedirects(response, "/admin/cabinet/file/")
        messages = [str(m) for m in response.wsgi_request._messages]
        self.assertEqual(len(messages), 1)
        self.assertTrue(
            messages[0].startswith(
                "Cannot delete the folder &#x27;Test 1&#x27; because it is protected by related objects:"
            )
        )

        self.assertEqual(Folder.objects.count(), 1)  # not deleted

        file.delete()

        # Create a subfolder, but deleting should succeed anyway
        Folder.objects.create(parent=folder, name="Anything")

        response = c.post(
            "/admin/cabinet/file/folder/%s/" % folder.id,
            {"name": folder.name, "_delete_folder": True},
        )

        self.assertRedirects(response, "/admin/cabinet/file/")
        self.assertEqual(Folder.objects.count(), 0)

        self.assertNoMediaFiles()

    def test_breadcrumbs(self):
        folder = Folder.objects.create(name="Test")
        subfolder = Folder.objects.create(name="Sub", parent=folder)
        c = self.login()

        response = c.get(f"/admin/cabinet/file/?folder__id__exact={subfolder.pk}")
        crumbs = [
            '<a href="/admin/">Home</a>',
            '<a href="/admin/cabinet/">Cabinet media library</a>',
            '<a href=".">Root folder</a>',
            f'<a href="?&amp;folder__id__exact={folder.pk}">Test</a>',
        ]
        if django.VERSION >= (6, 1):
            expected = "".join(
                [
                    '<ol class="breadcrumbs">',
                    *(f"<li>{crumb}</li>" for crumb in crumbs),
                    '<li aria-current="page">Sub</li>',
                    "</ol>",
                ]
            )
        else:
            expected = (
                '<div class="breadcrumbs">'
                + " &rsaquo; ".join([*crumbs, "Sub"])
                + "</div>"
            )
        self.assertContains(response, expected, html=True)

    def test_upload(self):
        folder = Folder.objects.create(name="Test")
        c = self.login()

        response = c.get("/admin/cabinet/file/upload/")
        self.assertRedirects(response, "/admin/cabinet/file/")

        response = c.post("/admin/cabinet/file/upload/", {})
        self.assertEqual(response.status_code, 400)

        with open(self.image1_path, "rb") as image:
            response = c.post(
                "/admin/cabinet/file/add/",
                {"folder": folder.id, "image_file": image, "image_ppoi": "0.5x0.5"},
            )

        self.assertRedirects(
            response, f"/admin/cabinet/file/?folder__id__exact={folder.id}"
        )

        response = c.get("/admin/cabinet/file/?folder__id__exact=%s" % folder.id)

        self.assertContains(response, ">image.png <small>(4.9 KB)</small><", 1)
        self.assertContains(response, """../</a>""")
        self.assertContains(response, paginator(files=1), html=True)

        response = c.get("/admin/cabinet/file/")
        self.assertContains(
            response, '<a href="?&amp;folder__id__exact=%s">Test</a>' % folder.id
        )
        self.assertContains(response, paginator(files=0), html=True)

        f1 = File.objects.get()
        f1_name = f1.file.name
        f1_bytes = f1.file.read()

        self.assertEqual(
            [getattr(f1, field).name for field in f1.FILE_FIELDS], [f1_name, ""]
        )
        self.assertEqual(f1.download_type, "")

        with open(self.image1_path, "rb") as image:
            response = c.post(
                reverse("admin:cabinet_file_change", args=(f1.id,)),
                {"folder": folder.id, "image_file": image, "image_ppoi": "0.5x0.5"},
            )

        self.assertRedirects(
            response, f"/admin/cabinet/file/?folder__id__exact={folder.id}"
        )

        f2 = File.objects.get()
        f2_name = f2.file.name
        f2_bytes = f2.file.read()
        self.assertEqual(f2.download_type, "")

        self.assertNotEqual(f1_name, f2_name)
        self.assertEqual(f1_bytes, f2_bytes)

        with open(self.image2_path, "rb") as image:
            response = c.post(
                reverse("admin:cabinet_file_change", args=(f1.id,)),
                {
                    "folder": folder.id,
                    "image_file": image,
                    "image_ppoi": "0.5x0.5",
                    "_overwrite": True,
                },
            )

        self.assertRedirects(
            response, f"/admin/cabinet/file/?folder__id__exact={folder.id}"
        )

        f3 = File.objects.get()
        f3_name = f3.file.name
        f3_bytes = f3.file.read()

        self.assertEqual(f2_name, f3_name)
        self.assertNotEqual(f2_bytes, f3_bytes)

        # Top level search
        response = c.get("/admin/cabinet/file/?q=image")
        self.assertContains(response, paginator(files=1), html=True)

        # Folder with file inside
        response = c.get(f"/admin/cabinet/file/?folder__id__exact={folder.pk}&q=image")
        self.assertContains(response, paginator(files=1), html=True)

        # Other folder
        f2 = Folder.objects.create(name="Second")
        response = c.get(f"/admin/cabinet/file/?folder__id__exact={f2.pk}&q=image")
        self.assertContains(response, paginator(files=0), html=True)

        subfolder = Folder.objects.create(parent=folder, name="sub")
        f = File.objects.get()

        response = c.get(f"/admin/cabinet/file/folder/select/?files={f.pk}")
        self.assertContains(response, 'id="id_files_0"')
        self.assertContains(response, 'class="cabinet-folder-tree"')
        self.assertListEqual(
            list(response.context["adminform"].form.fields.keys()), ["files", "folder"]
        )

        response = c.post(
            "/admin/cabinet/file/folder/select/",
            {"files": f.pk, "folder": subfolder.pk},
        )
        self.assertRedirects(
            response, f"/admin/cabinet/file/?folder__id__exact={subfolder.pk}"
        )

        # f.folder = subfolder
        # f.save()

        # File is in a subfolder now
        response = c.get(f"/admin/cabinet/file/?folder__id__exact={folder.pk}")
        self.assertContains(response, paginator(files=0), html=True)

        # But can be found by searching
        response = c.get(f"/admin/cabinet/file/?folder__id__exact={folder.pk}&q=image")
        self.assertContains(response, paginator(files=1), html=True)

        response = c.get(
            f"/admin/cabinet/file/?folder__id__exact={folder.pk}&file_type=image_file"
        )
        self.assertContains(response, paginator(files=0), html=True)

        self.assertNoMediaFiles()

    def test_stuff(self):
        self.assertEqual(Folder.objects.count(), 0)
        self.assertEqual(File.objects.count(), 0)

    def test_dnd_upload(self):
        c = self.login()
        f = Folder.objects.create(name="Test")
        with io.BytesIO(b"invalid") as file:
            file.name = "image.jpg"  # but is not
            response = c.post(
                "/admin/cabinet/file/upload/", {"folder": f.id, "file": file}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content.decode("utf-8"))["success"], True)

        with open(self.image1_path, "rb") as image:
            response = c.post(
                "/admin/cabinet/file/upload/", {"folder": f.id, "file": image}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content.decode("utf-8"))["success"], True)

        response = c.get("/admin/cabinet/file/?folder__id__exact=%s" % f.id)

        self.assertContains(response, paginator(files=2), html=True)
        self.assertContains(
            response,
            # One valid image and a file with an image-like extension
            '<span class="download download-image">',
            1,
        )
        self.assertContains(response, '<img src="/media/__processed__/', 1)

        self.assertNoMediaFiles()

    def test_raw_id_fields(self):
        c = self.login()
        response = c.get("/admin/cabinet/file/?_to_field=id&_popup=1")
        self.assertContains(
            response,
            """
<a href="/admin/cabinet/file/folder/add/?_popup=1&amp;_to_field=id&amp;parent="
    class="addlink">
  Add folder
</a>
            """,
            html=True,
        )

        response = c.post(
            "/admin/cabinet/file/folder/add/?_popup=1&_to_field=id", {"name": "Test"}
        )
        f = Folder.objects.get()
        files_url = (
            "/admin/cabinet/file/?_popup=1&_to_field=id&folder__id__exact=%s" % f.id
        )
        self.assertRedirects(response, files_url)

        response = c.get(files_url)
        self.assertContains(
            response,
            '<a href="?_popup=1&amp;_to_field=id"><span class="folder"></span></a>',
        )
        # We do not need to test adding files -- that's covered by Django.

    def test_get_file_model(self):
        self.assertEqual(settings.CABINET_FILE_MODEL, "cabinet.File")
        self.assertEqual(get_file_model(), File)

        with override_settings(CABINET_FILE_MODEL="bla"):
            self.assertRaises(ImproperlyConfigured, get_file_model)

        with override_settings(CABINET_FILE_MODEL="stuff.stuff"):
            self.assertRaises(ImproperlyConfigured, get_file_model)

    def test_ckeditor_filebrowser(self):
        folder = Folder.objects.create(name="Root")
        file = File(folder=folder)
        content = ContentFile("Hello")
        file.download_file.save("hello.txt", content)

        client = self.login()
        response = client.get(
            f"/admin/cabinet/file/?_popup=1&CKEditor=editor&CKEditorFuncNum=1&langCode=en&folder__id__exact={folder.pk}"
        )
        self.assertContains(response, "data-ckeditor-function", 2)  # Icon and name

        data = [
            json.loads(html.unescape(match))
            for match in re.findall(
                r'data-ckeditor-data="([^"]*)"', response.content.decode()
            )
        ]
        self.assertEqual(len(data), 2)
        for item in data:
            self.assertEqual(item["id"], file.pk)
            self.assertEqual(item["caption"], "")

    def test_editing(self):
        folder = Folder.objects.create(name="Root")
        file = File(folder=folder)
        content = ContentFile("Hello")
        file.download_file.save("hello.txt", content)

        c = self.login()
        response = c.post(
            reverse("admin:cabinet_file_change", args=(file.id,)),
            {
                "folder": folder.id,
                "caption": "Hello world",
                "image_ppoi": file.image_ppoi,
                "download_file": "",
                "image_file": "",
            },
        )
        self.assertRedirects(
            response, f"/admin/cabinet/file/?folder__id__exact={folder.id}"
        )

    def test_overwrite_without_new(self):
        folder = Folder.objects.create(name="Root")
        file = File(folder=folder)
        content = ContentFile("Hello")
        file.download_file.save("hello.txt", content)

        c = self.login()
        response = c.post(
            reverse("admin:cabinet_file_change", args=(file.id,)),
            {
                "folder": folder.id,
                "caption": "Hello world",
                "image_ppoi": file.image_ppoi,
                "download_file": "",
                "image_file": "",
                "_overwrite": "on",
            },
        )
        self.assertRedirects(
            response, f"/admin/cabinet/file/?folder__id__exact={folder.id}"
        )

        file.refresh_from_db()
        self.assertFalse(file._overwrite)

    def test_invalid_folder(self):
        c = self.login()
        response = c.get("/admin/cabinet/file/?folder__id__exact=anything")
        self.assertRedirects(response, "/admin/cabinet/file/?e=1")

    def test_cabinet_foreign_key(self):
        folder = Folder.objects.create(name="Root")
        file = File(folder=folder)
        content = ContentFile("Hello")
        file.download_file.save("hello.txt", content)

        c = self.login()
        response = c.get("/admin/testapp/stuff/add/")

        self.assertContains(
            response,
            'href="/admin/cabinet/file/?_to_field=id&amp;folder__id__exact=last"',
        )

        stuff = Stuff.objects.create(title="Test", file=file)
        response = c.get(reverse("admin:testapp_stuff_change", args=(stuff.id,)))

        self.assertContains(
            response,
            f'href="/admin/cabinet/file/?_to_field=id&amp;folder__id__exact={folder.id}"',
        )

        filefield = Stuff._meta.get_field("file")
        formfield = filefield.formfield()
        self.assertTrue(isinstance(formfield.widget, forms.Select))

        _name, path, _args, _kwargs = filefield.deconstruct()
        self.assertEqual(path, "django.db.models.ForeignKey")

    def test_two_files(self):
        folder = Folder.objects.create(name="Root")
        file = File(folder=folder)
        with open(self.image1_path, "rb") as image:
            file.image_file.save("hello.jpg", ContentFile(image.read()))

        file.full_clean()  # Everything well

        content = ContentFile("Hello")
        file.download_file.save("hello.txt", content, save=False)
        with self.assertRaises(ValidationError):
            file.full_clean()

    def test_file_add_folder_preselect(self):
        folder = Folder.objects.create(name="Root")
        c = self.login()

        response = c.get("/admin/cabinet/file/add/")
        self.assertContains(response, '<option value="" selected>-')

        response = c.get(f"/admin/cabinet/file/add/?folder={folder.id}")
        self.assertContains(
            response, f'<option value="{folder.id}" selected>Root</option>'
        )

    def test_folder_duplicate(self):
        folder = Folder.objects.create(name="Root")
        folder.full_clean()  # Cleaning self works.
        with self.assertRaises(ValidationError):
            Folder(name="Root").full_clean()

    def test_invalid_files_no_admin_crash(self):
        folder = Folder.objects.create(name="Root")
        file = File(folder=folder)

        with open(self.image1_path, "rb") as image:
            image1_bytes = image.read()

        file.image_file.save("image.png", ContentFile(image1_bytes))
        with open(file.image_file.path, "wb") as f:
            f.write(image1_bytes[:500])

        File(folder=folder, file_size=0).save_base()  # No file at all

        c = self.login()
        response = c.get(f"/admin/cabinet/file/?folder__id__exact={folder.id}")
        self.assertContains(response, '<span class="broken-image"></span>', 1)

    def test_large_upload(self):
        c = self.login()
        f = Folder.objects.create(name="Test")
        # Big enough for Django to create a temporary file
        with io.BytesIO(b"0123456789" * 1024 * 1024) as file:
            file.name = "blob.txt"
            response = c.post(
                "/admin/cabinet/file/upload/", {"folder": f.id, "file": file}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content.decode("utf-8"))["success"], True)

    def test_folder_editing(self):
        parent = Folder.objects.create(name="Root")
        folder = Folder.objects.create(name="Test", parent=parent)

        c = self.login()
        response = c.post(
            f"/admin/cabinet/file/folder/{folder.id}/",
            {"name": folder.name, "parent": parent.id},
        )
        self.assertRedirects(
            response, f"/admin/cabinet/file/?folder__id__exact={parent.id}"
        )

    def test_last_folder(self):
        folder = Folder.objects.create(name="Root")

        c = self.login()
        response = c.get("/admin/cabinet/file/?_popup=1&folder__id__exact=last")
        self.assertRedirects(response, "/admin/cabinet/file/?_popup=1")

        c.get(f"/admin/cabinet/file/?folder__id__exact={folder.id}")
        response = c.get("/admin/cabinet/file/?folder__id__exact=last")
        self.assertRedirects(
            response, f"/admin/cabinet/file/?folder__id__exact={folder.id}"
        )
        self.assertEqual(c.cookies["cabinet_folder"].value, str(folder.id))

        response = c.get("/admin/cabinet/file/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(c.cookies["cabinet_folder"].value, "")

    def test_change_type(self):
        folder = Folder.objects.create(name="Test")
        c = self.login()

        with open(self.image1_path, "rb") as image:
            response = c.post(
                "/admin/cabinet/file/add/",
                {"folder": folder.id, "image_file": image, "image_ppoi": "0.5x0.5"},
            )

        self.assertRedirects(
            response, f"/admin/cabinet/file/?folder__id__exact={folder.id}"
        )

        f1 = File.objects.get()
        self.assertEqual(f1.download_file, "")

        with open(self.image1_path, "rb") as image:
            response = c.post(
                reverse("admin:cabinet_file_change", args=(f1.id,)),
                {
                    "folder": folder.id,
                    "image_file-clear": True,
                    "image_ppoi": "0.5x0.5",
                    "download_file": image,
                },
            )

        self.assertRedirects(
            response, f"/admin/cabinet/file/?folder__id__exact={folder.id}"
        )

        f1 = File.objects.get()
        self.assertEqual(f1.image_file, "")

    @isolate_apps("testapp")
    def test_custom_file(self):
        class NonModelMixin:
            pass

        class CustomFile(AbstractFile, NonModelMixin, DownloadMixin):
            FILE_FIELDS = ["download_file"]

        # Shouldn't crash (did choke on the mixin before #9)
        determine_accept_file_functions(CustomFile)

        self.assertEqual(
            CustomFile._accept_file_functions,
            [DownloadMixin.accept_file],
        )

        self.assertEqual(
            CustomFile._file_mixin_fieldsets,
            [
                {
                    "verbose_name": "download",
                    "fields": ["download_file"],
                    "file_field": "download_file",
                }
            ],
        )

    @patch(
        "cabinet.management.commands.archive_cabinet_folder._get_random_suffix",
        return_value="asdf",
    )
    def test_archive_management_command(self, patched__get_random_suffix):
        output = "archive.zip"
        folder = Folder.objects.create(name="Top")
        subfolder = Folder.objects.create(parent=folder, name="Sub")

        for _ in range(2):
            file = File(folder=subfolder)
            file.download_file.save("hello.txt", ContentFile("Hello"))

        # enforce duplicate names
        File.objects.all().update(file_name="hello.txt")

        with tempfile.TemporaryDirectory() as tmp_dir:
            output = Path(tmp_dir) / "output.zip"
            call_command("archive_cabinet_folder", folder_id=folder.id, output=output)
            with ZipFile(output, "r") as zip_file:
                self.assertEqual(
                    zip_file.namelist(),
                    [
                        "Top/Sub/hello.txt",
                        "Top/Sub/hello_asdf.txt",
                    ],
                )

    def test_root_folder_name_may_match_subfolder_name(self):
        parent = Folder.objects.create(name="Root")
        Folder.objects.create(name="Images", parent=parent)
        Folder(name="Images").full_clean()  # Doesn't raise

    def test_invalid_query_parameters(self):
        c = self.login()
        response = c.get("/admin/cabinet/file/add/?folder=abc")
        self.assertEqual(response.status_code, 200)

        response = c.get("/admin/cabinet/file/folder/abc/")
        self.assertEqual(response.status_code, 404)

        response = c.get("/admin/cabinet/file/folder/select/")
        self.assertRedirects(response, "/admin/cabinet/file/")

        response = c.get("/admin/cabinet/file/folder/select/?files=abc")
        self.assertRedirects(response, "/admin/cabinet/file/")

        folder = Folder.objects.create(name="Root")
        response = c.get(
            f"/admin/cabinet/file/?folder__id__exact={folder.pk}&file_type=folder"
        )
        self.assertEqual(response.status_code, 200)

    def test_staff_without_permissions(self):
        folder = Folder.objects.create(name="Root")
        file = File(folder=folder)
        file.download_file.save("hello.txt", ContentFile("Hello"))
        other = Folder.objects.create(name="Other")

        user = User(username="staff", is_staff=True)
        user.set_password("staff")
        user.save()
        c = Client()
        c.login(username="staff", password="staff")

        response = c.post(
            "/admin/cabinet/file/upload/",
            {"folder": folder.pk, "file": ContentFile(b"Hi", name="hi.txt")},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(File.objects.count(), 1)

        response = c.post(
            "/admin/cabinet/file/folder/select/",
            {"files": file.pk, "folder": other.pk},
        )
        self.assertEqual(response.status_code, 403)
        file.refresh_from_db()
        self.assertEqual(file.folder, folder)

        response = c.post(
            "/admin/cabinet/file/move/",
            {"files": file.pk, "folder": other.pk},
        )
        self.assertEqual(response.status_code, 403)
        file.refresh_from_db()
        self.assertEqual(file.folder, folder)

    def test_move_to_folder_action_requires_change_permission(self):
        from django.contrib.auth.models import Permission

        folder = Folder.objects.create(name="Root")
        file = File(folder=folder)
        file.download_file.save("hello.txt", ContentFile("Hello"))
        user = User(username="staff", is_staff=True)
        user.set_password("staff")
        user.save()
        user.user_permissions.set(
            Permission.objects.filter(
                content_type__app_label="cabinet", codename="view_file"
            )
        )
        c = Client()
        c.login(username="staff", password="staff")

        response = c.get(f"/admin/cabinet/file/?folder__id__exact={folder.pk}")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'value="move_to_folder"')

        user.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="cabinet", codename="change_file"
            )
        )
        c.login(username="staff", password="staff")  # Reset permission cache
        response = c.get(f"/admin/cabinet/file/?folder__id__exact={folder.pk}")
        self.assertContains(response, 'value="move_to_folder"')

    def test_files_by_pk_use_admin_queryset(self):
        folder = Folder.objects.create(name="Root")
        other = Folder.objects.create(name="Other")
        hidden = File(folder=folder)
        hidden.download_file.save("hidden.txt", ContentFile("Hello"))
        c = self.login()

        with hidden_files(hidden):
            response = c.get(f"/admin/cabinet/file/folder/select/?files={hidden.pk}")
            self.assertRedirects(response, "/admin/cabinet/file/")

            response = c.post(
                "/admin/cabinet/file/folder/select/",
                {"files": hidden.pk, "folder": other.pk},
            )
            hidden.refresh_from_db()
            self.assertEqual(hidden.folder, folder)

    def test_folders_by_pk_use_admin_queryset(self):
        folder = Folder.objects.create(name="Root")
        hidden = Folder.objects.create(name="Hidden")
        file = File(folder=folder)
        file.download_file.save("hello.txt", ContentFile("Hello"))
        c = self.login()

        with hidden_folders(hidden):
            response = c.get(f"/admin/cabinet/file/folder/{hidden.pk}/")
            self.assertEqual(response.status_code, 404)
            response = c.post(
                f"/admin/cabinet/file/folder/{hidden.pk}/",
                {"name": "Changed", "_delete_folder": True},
            )
            self.assertEqual(response.status_code, 404)
            hidden.refresh_from_db()
            self.assertEqual(hidden.name, "Hidden")

            response = c.get(f"/admin/cabinet/file/?folder__id__exact={hidden.pk}")
            self.assertRedirects(response, "/admin/cabinet/file/?e=1")

            response = c.get(
                f"/admin/cabinet/file/folder-tree/?folder__id__exact={hidden.pk}"
            )
            self.assertEqual(response.status_code, 404)

            response = c.get(f"/admin/cabinet/file/add/?folder={hidden.pk}")
            self.assertIsNone(response.context["cabinet"]["folder"])

            response = c.post(
                "/admin/cabinet/file/upload/",
                {"folder": hidden.pk, "file": ContentFile(b"Hi", name="hi.txt")},
            )
            self.assertEqual(response.status_code, 400)
            self.assertEqual(File.objects.count(), 1)

            response = c.post(
                "/admin/cabinet/file/move/",
                {"files": file.pk, "folder": hidden.pk},
            )
            self.assertEqual(response.status_code, 400)
            file.refresh_from_db()
            self.assertEqual(file.folder, folder)

        # Without a registered folder admin all folders may be used
        response = c.post(
            "/admin/cabinet/file/move/",
            {"files": file.pk, "folder": hidden.pk},
        )
        self.assertEqual(response.status_code, 200)
        file.refresh_from_db()
        self.assertEqual(file.folder, hidden)

    def test_folder_choices_and_counts_use_admin_querysets(self):
        root = Folder.objects.create(name="Root")
        Folder.objects.create(name="Sub", parent=root)
        hidden = Folder.objects.create(name="Secret")
        hidden_sub = Folder.objects.create(name="Secret sub", parent=root)
        file = File(folder=root)
        file.download_file.save("hello.txt", ContentFile("Hello"))
        hidden_file = File(folder=root)
        hidden_file.download_file.save("hidden.txt", ContentFile("Hello"))
        c = self.login()

        with hidden_folders(hidden, hidden_sub), hidden_files(hidden_file):
            response = c.get("/admin/cabinet/file/")
            self.assertNotContains(response, "Secret")
            [child] = response.context["cabinet"]["folder_children"]
            self.assertEqual(child, root)
            self.assertEqual((child.num_subfolders, child.num_files), (1, 1))

            response = c.get(f"/admin/cabinet/file/?folder__id__exact={root.pk}")
            self.assertNotContains(response, "Secret")

            response = c.get(
                f"/admin/cabinet/file/folder-tree/?folder__id__exact={root.pk}"
            )
            self.assertContains(response, "Sub")
            self.assertNotContains(response, "Secret")

            response = c.get("/admin/cabinet/file/folder/add/")
            self.assertContains(response, "Root")
            self.assertNotContains(response, "Secret")
            response = c.post(
                "/admin/cabinet/file/folder/add/",
                {"name": "New", "parent": hidden.pk},
            )
            self.assertEqual(response.status_code, 200)
            self.assertFalse(Folder.objects.filter(name="New").exists())

            response = c.get(f"/admin/cabinet/file/folder/select/?files={file.pk}")
            self.assertContains(response, "Root")
            self.assertNotContains(response, "Secret")
            response = c.post(
                "/admin/cabinet/file/folder/select/",
                {"files": file.pk, "folder": hidden.pk},
            )
            self.assertEqual(response.status_code, 200)
            file.refresh_from_db()
            self.assertEqual(file.folder, root)

            response = c.get(f"/admin/cabinet/file/{file.pk}/change/")
            self.assertContains(response, "Root")
            self.assertNotContains(response, "Secret")

    def test_search_param_empty(self):
        folder = Folder.objects.create(name="Root")
        subfolder = Folder.objects.create(name="Sub", parent=folder)
        file = File(folder=subfolder)
        file.download_file.save("hello.txt", ContentFile("Hello"))

        c = self.login()
        response = c.get(f"/admin/cabinet/file/?folder__id__exact={folder.pk}&q=")
        self.assertContains(response, paginator(files=0), html=True)

    def test_protected_folder_delete_message_escaped(self):
        folder = Folder.objects.create(name="Root")
        for _i in range(12):
            file = File(folder=folder)
            file.download_file.save("hello.txt", ContentFile("Hello"))
        File.objects.update(file_name="<b>bold</b>.txt")

        c = self.login()
        with patch("django.contrib.admin.sites.AdminSite.is_registered") as reg:
            reg.return_value = False
            response = c.post(
                f"/admin/cabinet/file/folder/{folder.pk}/",
                {"name": "Root", "_delete_folder": True},
                follow=True,
            )
        self.assertNotContains(response, "<b>bold</b>")
        self.assertContains(response, "&lt;b&gt;bold&lt;/b&gt;.txt", 10)

    def test_raw_id_widget_without_registered_file_admin(self):
        from django.contrib import admin

        from cabinet.fields import CabinetFileRawIdWidget

        widget = CabinetFileRawIdWidget(
            Stuff._meta.get_field("file").remote_field, admin.AdminSite()
        )
        widget.render("file", None)  # Doesn't crash

    def test_raw_id_widget_shows_lazy_preview(self):
        from django.contrib import admin

        from cabinet.fields import CabinetFileRawIdWidget

        folder = Folder.objects.create(name="Root")
        file = File(folder=folder)
        with open(self.image1_path, "rb") as image:
            file.image_file.save("hello.jpg", ContentFile(image.read()))

        widget = CabinetFileRawIdWidget(
            Stuff._meta.get_field("file").remote_field, admin.site
        )
        html = widget.render("file", file.pk)
        # The thumbnail of the PPOI widget, not the original
        match = re.search(r'<img loading="lazy" src="([^"]+)"', html)
        self.assertTrue(match)
        self.assertIn("/__processed__/", match[1])
        self.assertNotEqual(match[1], file.image_file.url)
        self.assertTrue(
            file.image_file.storage.exists(match[1].removeprefix(settings.MEDIA_URL))
        )

    def test_preview_url_of_other_file_models(self):
        from types import SimpleNamespace

        from django.db import models
        from django.db.models.fields.files import FieldFile, ImageFieldFile

        from cabinet.fields import preview_url

        # The file model is swappable and may not have an imagefield field
        self.assertEqual(preview_url(None), "")
        self.assertEqual(preview_url(SimpleNamespace()), "")
        self.assertEqual(
            preview_url(SimpleNamespace(image_file=None)),
            "",
        )
        self.assertEqual(
            preview_url(
                SimpleNamespace(image_file=FieldFile(None, models.FileField(), "a.txt"))
            ),
            "",
        )
        self.assertEqual(
            preview_url(
                SimpleNamespace(
                    image_file=ImageFieldFile(None, models.ImageField(), "")
                )
            ),
            "",
        )
        self.assertEqual(
            preview_url(
                SimpleNamespace(
                    image_file=ImageFieldFile(None, models.ImageField(), "a.png")
                )
            ),
            f"{settings.MEDIA_URL}a.png",
        )

    def test_archive_multiple_dots(self):
        folder = Folder.objects.create(name="Top")
        for _ in range(2):
            file = File(folder=folder)
            file.download_file.save("a.b.txt", ContentFile("Hello"))
        File.objects.update(file_name="a.b.txt")

        with (
            patch(
                "cabinet.management.commands.archive_cabinet_folder._get_random_suffix",
                return_value="asdf",
            ),
            tempfile.TemporaryDirectory() as tmp_dir,
        ):
            output = Path(tmp_dir) / "output.zip"
            call_command("archive_cabinet_folder", folder_id=folder.id, output=output)
            with ZipFile(output, "r") as zip_file:
                self.assertEqual(
                    zip_file.namelist(), ["Top/a.b.txt", "Top/a.b_asdf.txt"]
                )

    def test_folder_permissions(self):
        from django.contrib.auth.models import Permission

        folder = Folder.objects.create(name="Root")

        user = User(username="staff", is_staff=True)
        user.set_password("staff")
        user.save()
        user.user_permissions.set(
            Permission.objects.filter(
                content_type__app_label="cabinet", content_type__model="file"
            )
        )
        c = Client()
        c.login(username="staff", password="staff")

        response = c.get("/admin/cabinet/file/folder/add/")
        self.assertEqual(response.status_code, 403)
        response = c.get(f"/admin/cabinet/file/folder/{folder.pk}/")
        self.assertEqual(response.status_code, 403)

        user.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="cabinet",
                codename__in=["add_folder", "change_folder"],
            )
        )
        c.login(username="staff", password="staff")  # Reset permission cache

        response = c.get("/admin/cabinet/file/folder/add/")
        self.assertEqual(response.status_code, 200)
        response = c.post(
            f"/admin/cabinet/file/folder/{folder.pk}/",
            {"name": "Root", "_delete_folder": True},
        )
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Folder.objects.filter(pk=folder.pk).exists())

    def test_search_by_id(self):
        folder = Folder.objects.create(name="Root")
        other = Folder.objects.create(name="Other")
        file = File(folder=folder)
        file.download_file.save("hello.txt", ContentFile("Hello"))
        file2 = File(folder=other)
        file2.download_file.save(f"file-{file.pk}.txt", ContentFile("Hello"))

        c = self.login()
        response = c.get(f"/admin/cabinet/file/?q={file.pk}")
        self.assertContains(response, paginator(files=2), html=True)

        response = c.get(
            f"/admin/cabinet/file/?folder__id__exact={other.pk}&q={file.pk}"
        )
        self.assertContains(response, paginator(files=1), html=True)
        self.assertContains(response, f"file-{file.pk}.txt")

    def test_sorting(self):
        folder = Folder.objects.create(name="Root")
        for name in ["b.txt", "a.txt", "c.txt"]:
            file = File(folder=folder)
            file.download_file.save(name, ContentFile("Hello"))

        c = self.login()
        for o, expected in [
            ("2", ["a.txt", "b.txt", "c.txt"]),
            ("-2", ["c.txt", "b.txt", "a.txt"]),
            ("4", ["b.txt", "a.txt", "c.txt"]),
            ("-5", ["c.txt", "a.txt", "b.txt"]),
        ]:
            response = c.get(
                f"/admin/cabinet/file/?folder__id__exact={folder.pk}&o={o}"
            )
            self.assertEqual(
                [f.file_name for f in response.context["cl"].result_list], expected
            )

    def test_folder_tree(self):
        root = Folder.objects.create(name="Root")
        sub = Folder.objects.create(name="Sub", parent=root)
        subsub = Folder.objects.create(name="Subsub", parent=sub)
        other = Folder.objects.create(name="Other")
        c = self.login()

        response = c.get("/admin/cabinet/file/")
        self.assertContains(response, "cabinet-sidebar")
        self.assertContains(response, '<a href="?" class="current">Root folder</a>')
        content = response.content.decode()
        # Root folders are sorted alphabetically
        self.assertLess(
            content.index(f'data-cabinet-folder="{other.pk}"'),
            content.index(f'data-cabinet-folder="{root.pk}"'),
        )

        response = c.get(f"/admin/cabinet/file/?folder__id__exact={sub.pk}")
        self.assertContains(response, '<a href="?">Root folder</a>')
        self.assertContains(
            response,
            f'<a href="?folder__id__exact={sub.pk}" data-cabinet-folder="{sub.pk}"'
            f' class="current">Sub</a>',
        )
        self.assertContains(response, f'data-cabinet-folder="{subsub.pk}"')
        content = response.content.decode()
        # The root folder containing the current folder is shown first
        self.assertLess(
            content.index(f'data-cabinet-folder="{root.pk}"'),
            content.index(f'data-cabinet-folder="{other.pk}"'),
        )

    def test_favorites(self):
        root = Folder.objects.create(name="Root")
        sub = Folder.objects.create(name="Sub", parent=root)
        other = Folder.objects.create(name="Other")
        c = self.login()
        cookie = f"cabinet_favorites_{self.user.pk}"

        response = c.get(f"/admin/cabinet/file/?folder__id__exact={sub.pk}")
        self.assertNotContains(response, "<h2>Favorites</h2>")
        self.assertContains(
            response,
            f'data-cabinet-favorite="{sub.pk}" data-cabinet-favorites-cookie="{cookie}"'
            ' aria-pressed="false"',
        )

        # Favorites are shown in the order they were added; unknown and
        # invalid ids and duplicates are ignored
        c.cookies[cookie] = f"{sub.pk}.999.x..{other.pk}.{sub.pk}"
        response = c.get(f"/admin/cabinet/file/?folder__id__exact={sub.pk}")
        self.assertContains(response, "<h2>Favorites</h2>")
        self.assertContains(
            response,
            f'<a href="?&amp;folder__id__exact={sub.pk}" data-cabinet-folder="{sub.pk}"'
            ' class="current">Root / Sub</a>',
            html=True,
        )
        self.assertContains(
            response,
            f'<a href="?&amp;folder__id__exact={other.pk}"'
            f' data-cabinet-folder="{other.pk}">Other</a>',
            html=True,
        )
        self.assertContains(response, 'aria-pressed="true"', 1)
        content = response.content.decode()
        self.assertLess(
            content.index(">Root / Sub<"),
            content.index(">Other<"),
        )

        # The cookie of another user is ignored
        c.cookies[cookie] = ""
        c.cookies["cabinet_favorites_0"] = str(sub.pk)
        response = c.get("/admin/cabinet/file/")
        self.assertNotContains(response, "<h2>Favorites</h2>")
        self.assertNotContains(response, 'aria-pressed="true"')

        # The folders in the list have a star too
        c.cookies[cookie] = str(other.pk)
        response = c.get("/admin/cabinet/file/")
        for folder, pressed in [(root, "false"), (other, "true")]:
            self.assertContains(
                response,
                f'data-cabinet-favorite="{folder.pk}"'
                f' data-cabinet-favorites-cookie="{cookie}" aria-pressed="{pressed}"',
                1,
            )
        self.assertNotContains(response, f'data-cabinet-favorite="{sub.pk}"')

        # Favorites are restricted to the folders in the tree
        c.cookies[cookie] = f"{sub.pk}.{other.pk}"
        with patch(
            "cabinet.admin.FileAdmin.get_folder_tree_queryset",
            return_value=Folder.objects.exclude(pk=other.pk),
        ):
            response = c.get("/admin/cabinet/file/")
        self.assertContains(response, ">Root / Sub</a>")
        self.assertContains(response, f'data-cabinet-favorite="{root.pk}"')
        self.assertNotContains(response, f'data-cabinet-favorite="{other.pk}"')

        # No favorites when searching
        response = c.get("/admin/cabinet/file/?q=x")
        self.assertNotContains(response, "<h2>Favorites</h2>")

    def test_folder_tree_lazy(self):
        root = Folder.objects.create(name="Root")
        sub = Folder.objects.create(name="Sub", parent=root)
        subsub = Folder.objects.create(name="Subsub", parent=sub)
        Folder.objects.create(name="Subsubsub", parent=subsub)
        other = Folder.objects.create(name="Other")
        Folder.objects.create(name="Other sub", parent=other)
        c = self.login()

        # Only root folders are loaded, subfolders when expanding them
        response = c.get("/admin/cabinet/file/")
        self.assertContains(response, "data-cabinet-lazy", 2)
        self.assertNotContains(response, f'data-cabinet-folder="{sub.pk}"')

        # The path to the current folder and its children are loaded
        response = c.get(f"/admin/cabinet/file/?folder__id__exact={sub.pk}&o=1")
        self.assertContains(response, f'data-cabinet-folder="{subsub.pk}"')
        self.assertContains(response, "data-cabinet-lazy", 2)

        response = c.get(
            f"/admin/cabinet/file/folder-tree/?folder__id__exact={sub.pk}&o=1"
        )
        self.assertEqual(
            response.content.decode(),
            "<li><details data-cabinet-lazy><summary>"
            f'<a href="?o=1&amp;folder__id__exact={subsub.pk}"'
            f' data-cabinet-folder="{subsub.pk}">Subsub</a>'
            "</summary><ul></ul></details></li>",
        )

        response = c.get(
            f"/admin/cabinet/file/folder-tree/?folder__id__exact={subsub.pk}"
        )
        self.assertContains(response, '<li class="leaf">')

        response = c.get("/admin/cabinet/file/folder-tree/?folder__id__exact=x")
        self.assertEqual(response.status_code, 404)
        response = c.get("/admin/cabinet/file/folder-tree/")
        self.assertEqual(response.status_code, 404)

    def test_move(self):
        folder = Folder.objects.create(name="Root")
        other = Folder.objects.create(name="Other")
        files = []
        for name in ["a.txt", "b.txt", "c.txt"]:
            file = File(folder=folder)
            file.download_file.save(name, ContentFile("Hello"))
            files.append(file)
        c = self.login()

        response = c.get("/admin/cabinet/file/move/")
        self.assertRedirects(response, "/admin/cabinet/file/")

        response = c.post("/admin/cabinet/file/move/", {"folder": other.pk})
        self.assertEqual(response.status_code, 400)

        response = c.post(
            "/admin/cabinet/file/move/",
            {"files": [files[0].pk, files[1].pk], "folder": other.pk},
        )
        self.assertEqual(
            response.json(),
            {
                "success": True,
                "count": 2,
                "undo": [{"folder": folder.pk, "files": [files[0].pk, files[1].pk]}],
            },
        )
        self.assertEqual(
            sorted(File.objects.filter(folder=other).values_list("pk", flat=True)),
            [files[0].pk, files[1].pk],
        )

        response = c.get(f"/admin/cabinet/file/?folder__id__exact={other.pk}")
        self.assertContains(response, "Moved 2 files to &quot;Other&quot;.")
        self.assertContains(response, 'class="cabinet-move info"')
        self.assertContains(response, 'id="cabinet-undo-move"')

        # Undoing moves files back to the folders they came from
        response = c.post(
            "/admin/cabinet/file/move/",
            {"files": [files[0].pk, files[2].pk], "folder": folder.pk},
        )
        self.assertEqual(
            response.json()["undo"],
            [
                {"folder": folder.pk, "files": [files[2].pk]},
                {"folder": other.pk, "files": [files[0].pk]},
            ],
        )

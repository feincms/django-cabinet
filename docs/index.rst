=========================================
django-cabinet - Media library for Django
=========================================

Version |release|

django-cabinet is a media library for Django implemented while trying to
write as little code as possible to keep maintenance at a minimum. At
the time of writing the projects consists of less than 1000 lines of
code (excluding tests), but still offers hierarchical folders,
downloads, images with primary point of interest (courtesy of
django-imagefield_) and drag-drop uploading of files directly
into the folder view.


Screenshots
===========

.. figure:: _static/root-folders.png

   List of root folders

.. figure:: _static/files-and-folders.png

   Folder view with subfolders and files

.. figure:: _static/image-ppoi.png

   File details with primary point of interest


Installation
============

- ``pip install django-cabinet``
- Add ``cabinet`` and ``imagefield`` to your ``INSTALLED_APPS``
- Maybe replace the file model by setting ``CABINET_FILE_MODEL``, but the
  default should be fine for most uses.


High-level overview
===================

django-cabinet comes with two concrete models, ``cabinet.File`` and
``cabinet.Folder``.

**Folders** can be nested into a hierarchy.

**Files** by default have two file fields, one for images based on
django-imagefield_ and one for downloads, a standard Django
``FileField``. Exactly one field has to be filled in. Files can only be
added to folders; files can never exist in the root folder.


Folder tree and moving files
============================

The file list shows a collapsible folder tree on the left. It starts
with a link to the root folder, followed by the root folder containing
the current folder and the remaining root folders sorted by name.
Subfolders are loaded when expanding a folder. Files
can be moved by dragging them onto a folder in the tree or onto the
subfolders and ``../`` in the file list. Dragging a selected file moves
all selected files. Collapsed folders in the tree expand when hovering
over them for a moment while dragging.

Override ``get_folder_tree_queryset`` to restrict the folders shown in
the tree, or return ``None`` to hide the tree:

.. code-block:: python

    from django.contrib import admin

    from cabinet.admin import FileAdmin
    from cabinet.models import File


    class NoTreeFileAdmin(FileAdmin):
        def get_folder_tree_queryset(self, request, folder):
            return None


    admin.site.unregister(File)
    admin.site.register(File, NoTreeFileAdmin)

Moving files by dragging them onto the folders in the file list still
works without the tree.


Generating thumbnails with django-imagefield
============================================

django-cabinet uses django-imagefield_ for the image file field. To
generate thumbnails, configure ``IMAGEFIELD_FORMATS`` in your settings
using ``cabinet.file.image_file`` as the key (or
``yourapp.file.image_file`` if you have replaced the file model):

.. code-block:: python

    IMAGEFIELD_FORMATS = {
        "cabinet.file.image_file": {
            "thumbnail": ["default", ("thumbnail", (400, 300))],
            "big": ["default", ("crop", (800, 600))],
        },
    }
    IMAGEFIELD_BIN_DEPTH = 2

The generated thumbnail URLs are then available on the image field
object in templates:

.. code-block:: html+django

    <img
      src="{{ your_file.file.thumbnail }}"
      alt="{{ your_file.caption }}{% if your_file.copyright %} - {{ your_file.copyright }}{% endif %}"
    />


Using cabinet files in your models
==================================

The recommended way to use cabinet files in your models is by using
``cabinet.fields.CabinetForeignKey``. When using ``raw_id_fields`` for
the file foreign key you automatically get an improved widget which 1.
allows directly uploading files inline without having to open the
``raw_id_fields`` popup and 2.  also displays small thumbnails for image
files.


Serving uploaded files safely
=============================

django-cabinet accepts files of any type, as it should: PDFs, office
documents, SVG graphics and so on. Everybody with the permission to add
files can therefore upload HTML or SVG files containing JavaScript. If they
are served from the site's own domain with their content type, browsers run
that JavaScript as part of the site, with access to the cookies of everybody
who opens the file. The same holds for every other way users can upload
files, which is why Django's documentation on `user-uploaded content
<https://docs.djangoproject.com/en/stable/topics/security/#user-uploaded-content>`__
recommends:

- Serving ``MEDIA_URL`` from a separate domain (not a subdomain of the
  site), for example a storage bucket or a CDN.
- Otherwise, letting the web server send ``X-Content-Type-Options: nosniff``
  and ``Content-Security-Policy: sandbox`` (or
  ``Content-Disposition: attachment``) for everything below ``MEDIA_URL``.


Using django-cabinet as a CKEditor filebrowser
==============================================

django-cabinet has built-in support for being used as a `CKEditor 4 file
manager
<https://ckeditor.com/docs/ckeditor4/latest/guide/dev_file_browse_upload.html>`__.
Currently, it only supports browsing files or images. Directly uploading
files isn't supported since the file browser API does not know about
cabinet's folders and folders are required for adding files to cabinet.

The values for using django-cabinet as a file and image browser follow
(assuming you're using the default file model):

.. code-block:: javascript

    CKEDITOR.config.filebrowserBrowseUrl = "/admin/cabinet/file/?_popup=1";
    CKEDITOR.config.filebrowserImageUrl = "/admin/cabinet/file/?_popup=1&file_type=image_file";

When a file is selected, django-cabinet calls
``window.opener.CKEDITOR.tools.callFunction(funcNum, url, data)``. The third
argument is additional data about the selected file which CKEditor 4 itself
ignores, but which other editors such as `django-prose-editor
<https://django-prose-editor.readthedocs.io/>`__ may use. This is
**experimental** and may change. The data looks as follows:

.. code-block:: javascript

    {
        "id": 42,  // The primary key of the file
        "alternative_text": "...",  // The image's alternative text
        "caption": "...",
        "copyright": "..."
    }

Fields which don't exist on the file model are set to an empty string.


Replacing the file model
========================

The file model is swappable, and should be easy to replace if you
require additional or different functionality. If, for example, you'd
want to move all PDFs to a different storage, build on the following
example code.

First, ``models.py``:

.. code-block:: python

    from django.db import models
    from django.db.models import signals
    from django.dispatch import receiver
    from django.utils.translation import gettext_lazy as _

    from cabinet.base import AbstractFile, ImageMixin, DownloadMixin

    class PDFMixin(models.Model):
        pdf_file = models.FileField(
            _('pdf'),
            upload_to=...,
            storage=...,
            blank=True,
        )

        class Meta:
            abstract = True
            verbose_name = _("PDF")
            verbose_name_plural = _("PDFs")

        # Cabinet requires a accept_file method on all mixins which
        # have a file field:
        def accept_file(self, value):
            if value.name.lower().endswith('.pdf'):
                self.pdf_file = value
                return True

    class File(AbstractFile, ImageMixin, PDFMixin, DownloadMixin):
        FILE_FIELDS = ['image_file', 'pdf_file', 'download_file']

        # Add caption and copyright, makes FileAdmin reuse easier.
        caption = models.CharField(
            _('caption'),
            max_length=1000,
            blank=True,
        )
        copyright = models.CharField(
            _('copyright'),
            max_length=1000,
            blank=True,
        )

        # Add additional fields if you want to.

    # If files should be automatically deleted (this is also the case when
    # using the default file model):
    @receiver(signals.post_delete, sender=File)
    def delete_files(sender, instance, **kwargs):
        instance.delete_files()


Next, ``admin.py``:

.. code-block:: python

    # You do not have to build on top of FileAdmin, but if there's no
    # good reason not to it's probably much less work. If not, you
    # still should take a long look at cabinet.base_admin.FileAdminBase

    from django.contrib import admin

    from cabinet.admin import FileAdmin

    from .models import File

    # The default should probably work fine.
    admin.site.register(File, FileAdmin)


Then, add ``CABINET_FILE_MODEL = 'yourapp.File'`` to your Django
settings and at last you're ready for running ``./manage.py
makemigrations`` and ``./manage.py migrate``.


.. include:: ../CHANGELOG.rst

.. _django-imagefield: https://django-imagefield.readthedocs.io/

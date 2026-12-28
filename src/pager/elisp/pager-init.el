;;; pager-init.el --- private Emacs for the pager program  -*- lexical-binding: t; -*-

;; Copyright (C) 2026 Brett Viren
;; SPDX-License-Identifier: GPL-3.0-or-later

;; Loaded by the daemon that `pager' starts with "emacs -Q".  It does not read
;; the user's Emacs configuration.  Input may come from anywhere, so nothing
;; here evaluates code found in the files being viewed.

;;; Code:

(require 'cl-lib)
(require 'json)
(require 'server)

(setq enable-local-variables nil
      enable-local-eval nil
      enable-dir-local-variables nil
      make-backup-files nil
      auto-save-default nil
      create-lockfiles nil
      vc-handled-backends nil
      inhibit-message t
      kill-emacs-query-functions nil
      treesit-font-lock-level 4
      gc-cons-threshold (* 64 1024 1024))

(defvar pager-idle-timeout 3600
  "Seconds without a request after which the daemon exits, or 0 for never.")

(defvar pager--last-use (float-time))

(run-with-timer 60 60
                (lambda ()
                  (when (and (> pager-idle-timeout 0)
                             (> (- (float-time) pager--last-use) pager-idle-timeout))
                    (pager-quit))))

;; Keep all state apart from that of the user's own Emacs.
(let ((folder (expand-file-name "pager/emacs/" (or (getenv "XDG_STATE_HOME") "~/.local/state"))))
  (make-directory folder t)
  (setq user-emacs-directory folder))

(defvar org-element-use-cache)
(defvar org-persist-directory)
(defvar org-id-track-globally)
(setq org-element-use-cache nil
      org-persist-directory (expand-file-name "org-persist" user-emacs-directory)
      org-id-track-globally nil)

(defun pager-quit ()
  "Exit without the hooks of packages, which may write files or ask."
  (run-with-timer 0 nil
                  (lambda ()
                    (when (stringp server-name)
                      (ignore-errors (delete-file (expand-file-name server-name server-socket-dir))))
                    (let ((kill-emacs-hook nil)
                          (kill-emacs-query-functions nil))
                      (kill-emacs))))
  t)

;;; Highlighting

(defconst pager--faces
  '((font-lock-comment-face . "comment")
    (font-lock-comment-delimiter-face . "comment")
    (font-lock-doc-face . "string.doc")
    (font-lock-doc-markup-face . "string.doc")
    (font-lock-string-face . "string")
    (font-lock-regexp-face . "string.regex")
    (font-lock-regexp-grouping-backslash . "string.escape")
    (font-lock-regexp-grouping-construct . "string.escape")
    (font-lock-escape-face . "string.escape")
    (font-lock-keyword-face . "keyword")
    (font-lock-builtin-face . "function.builtin")
    (font-lock-function-name-face . "function")
    (font-lock-function-call-face . "function")
    (font-lock-variable-name-face . "variable")
    (font-lock-variable-use-face . "variable")
    (font-lock-property-name-face . "attribute")
    (font-lock-property-use-face . "attribute")
    (font-lock-type-face . "type")
    (font-lock-constant-face . "constant")
    (font-lock-number-face . "number")
    (font-lock-operator-face . "operator")
    (font-lock-punctuation-face . "punctuation")
    (font-lock-bracket-face . "punctuation")
    (font-lock-delimiter-face . "punctuation")
    (font-lock-misc-punctuation-face . "punctuation")
    (font-lock-preprocessor-face . "preproc")
    (font-lock-warning-face . "comment.special")
    (font-lock-negation-char-face . "operator")
    (diff-added . "inserted")
    (diff-indicator-added . "inserted")
    (diff-removed . "deleted")
    (diff-indicator-removed . "deleted")
    (diff-header . "heading")
    (diff-file-header . "heading")
    (diff-hunk-header . "subheading")
    (org-level-1 . "heading")
    (org-level-2 . "subheading")
    (org-level-3 . "subheading")
    (org-level-4 . "subheading")
    (org-document-title . "heading")
    (org-document-info . "string")
    (org-document-info-keyword . "comment")
    (org-meta-line . "comment")
    (org-block-begin-line . "comment")
    (org-block-end-line . "comment")
    (org-drawer . "comment")
    (org-special-keyword . "comment")
    (org-property-value . "string")
    (org-link . "function")
    (org-code . "constant")
    (org-verbatim . "constant")
    (org-table . "type")
    (org-date . "attribute")
    (org-todo . "deleted")
    (org-done . "inserted")
    (org-tag . "label")
    (bold . "strong")
    (italic . "emphasis")
    (sh-quoted-exec . "function.builtin")
    (sh-heredoc . "string")
    (nxml-element-local-name . "tag")
    (nxml-attribute-local-name . "attribute")
    (nxml-attribute-value . "string")
    (css-selector . "tag")
    (css-property . "attribute")
    (makefile-targets . "function")
    (font-latex-sedate-face . "keyword")
    (tex-verbatim . "string"))
  "Token names understood by pager's themes for Emacs faces.")

(defconst pager--modes
  '(("bash" . sh-mode) ("zsh" . sh-mode) ("cpp" . c++-mode) ("c" . c-mode)
    ("elisp" . emacs-lisp-mode) ("common-lisp" . lisp-mode) ("tex" . latex-mode)
    ("ini" . conf-unix-mode) ("toml" . conf-toml-mode) ("make" . makefile-gmake-mode)
    ("json" . js-json-mode) ("javascript" . js-mode) ("xml" . nxml-mode)
    ("html" . mhtml-mode) ("groff" . nroff-mode) ("docker" . dockerfile-ts-mode)
    ("postscript" . ps-mode) ("rust" . rust-ts-mode) ("go" . go-ts-mode)
    ("typescript" . typescript-ts-mode) ("yaml" . yaml-ts-mode) ("lua" . lua-mode))
  "Major modes for language names that differ from the name of the mode.")

(defun pager--mode (lang)
  "Return a usable major mode for LANG or nil."
  (cl-find-if (lambda (mode) (and mode (fboundp mode)))
              (list (cdr (assoc lang pager--modes))
                    (intern (concat lang "-mode"))
                    (intern (concat lang "-ts-mode")))))

(defun pager--token (face)
  "Return the token name for the value FACE of a face property."
  (cond
   ((null face) nil)
   ((symbolp face)
    (or (cdr (assq face pager--faces))
        (and (facep face)
             (let ((parent (face-attribute face :inherit nil nil)))
               (and parent (not (eq parent 'unspecified)) (pager--token parent))))))
   ((keywordp (car-safe face)) (pager--token (plist-get face :inherit)))
   ((consp face) (cl-some #'pager--token face))))

(defun pager-highlight (in out lang)
  "Write the tokens of file IN, in language LANG, as JSON to file OUT."
  (setq pager--last-use (float-time))
  (let ((mode (pager--mode lang))
        (coding-system-for-read 'utf-8-unix)
        (coding-system-for-write 'utf-8-unix))
    (unless mode (error "Emacs has no mode for %s" lang))
    (with-temp-buffer
      (insert-file-contents in)
      (delay-mode-hooks (funcall mode))
      (font-lock-mode 1)
      (font-lock-ensure)
      (let ((pos (point-min)) line lines)
        (while (< pos (point-max))
          (let* ((next (next-single-property-change pos 'face nil (point-max)))
                 (name (or (pager--token (get-text-property pos 'face)) "text"))
                 (parts (split-string (buffer-substring-no-properties pos next) "\n")))
            (unless (string-empty-p (car parts))
              (push (vector name (car parts)) line))
            (dolist (part (cdr parts))
              (push (vconcat (nreverse line)) lines)
              (setq line (unless (string-empty-p part) (list (vector name part)))))
            (setq pos next)))
        (push (vconcat (nreverse line)) lines)
        (let ((json (json-serialize (vconcat (nreverse lines)))))
          (with-temp-file out
            (set-buffer-multibyte nil)
            (insert json))))))
  t)

;;; Org export

;; Org evaluates macros written as "(eval ...)" without asking.
(defun pager--disarm-macros (macros)
  "Replace those of MACROS that would evaluate code found in the file."
  (mapcar (lambda (macro)
            (if (and (stringp (cdr macro))
                     (string-match-p "\\`[ \t]*(eval\\>" (cdr macro)))
                (cons (car macro) (format "[macro %s not evaluated]" (car macro)))
              macro))
          macros))

(with-eval-after-load 'org-macro
  (advice-add 'org-macro--collect-macros :filter-return #'pager--disarm-macros))

(defvar org-export-use-babel)
(defvar org-confirm-babel-evaluate)
(defvar org-export-allow-bind-keywords)
(defvar org-resource-download-policy)
(defvar org-html-htmlize-output-type)
(defvar org-html-head-include-default-style)
(defvar org-export-with-broken-links)
(defvar org-export-with-toc)
(defvar org-export-with-section-numbers)
(defvar org-html-with-latex)
(defvar org-latex-src-block-backend)

(defun pager--define-environments (text)
  "Return the LaTeX TEXT with fallbacks for the environments of special blocks."
  (let (names (start 0))
    (while (string-match "^\\\\begin{\\([a-z]+\\)}" text start)
      (cl-pushnew (match-string 1 text) names :test #'string=)
      (setq start (match-end 0)))
    (string-replace
     "\\begin{document}\n"
     (concat
      (mapconcat (lambda (name)
                   (format "\\ifcsname %s\\endcsname\\else\\newenvironment{%s}{\\begin{quote}\\textbf{%s.} }{\\end{quote}}\\fi\n"
                           name name (capitalize name)))
                 (delete "document" names) "")
      "\\begin{document}\n")
     text)))

(defun pager-export (in out backend folder)
  "Export the org file IN to file OUT using BACKEND, \"html\" or \"latex\".
Relative names in the file are relative to FOLDER."
  (setq pager--last-use (float-time))
  (require 'org)
  (require 'ox)
  (require (intern (concat "ox-" backend)))
  (let ((org-export-use-babel nil)
        (org-confirm-babel-evaluate t)
        (org-export-allow-bind-keywords nil)
        (org-resource-download-policy nil)
        (org-html-htmlize-output-type nil)
        (org-html-head-include-default-style nil)
        (org-export-with-broken-links t)
        (org-html-with-latex 'verbatim)
        (org-export-with-toc (string= backend "latex"))
        (org-export-with-section-numbers (string= backend "latex"))
        (org-latex-src-block-backend 'verbatim)
        (coding-system-for-read 'utf-8-unix)
        (coding-system-for-write 'utf-8-unix)
        text)
    (with-temp-buffer
      (insert-file-contents in)
      (setq default-directory (file-name-as-directory folder))
      (delay-mode-hooks (org-mode))
      (setq text (org-export-as (intern backend))))
    (when (string= backend "latex")
      (setq text (pager--define-environments text)))
    (with-temp-file out (insert text)))
  t)

(provide 'pager-init)
;;; pager-init.el ends here

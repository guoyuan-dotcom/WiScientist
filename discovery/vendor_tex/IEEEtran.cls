% LAYOUT-APPROXIMATION SHIM — not the real IEEEtran. Reproduces the IEEE
% conference geometry (letter, 10pt Times, two 3.5in columns, 0.25in gutter,
% 9.25in text height) closely enough to estimate page count. Compile the
% delivered sources with the real IEEEtran.cls for the final PDF.
\NeedsTeXFormat{LaTeX2e}
\ProvidesClass{IEEEtran}[2026/01/01 layout shim]
\DeclareOption*{}
\ProcessOptions\relax
\LoadClass[twocolumn,10pt,letterpaper]{article}
\RequirePackage{mathptmx}
\RequirePackage[letterpaper,textwidth=7.25in,textheight=9.25in,top=0.75in,columnsep=0.25in,headsep=0pt,headheight=0pt]{geometry}
\RequirePackage{caption}
\captionsetup{font=footnotesize,labelsep=period,justification=raggedright,singlelinecheck=false}
\setlength{\parindent}{1em}
\setlength{\parskip}{0pt}
\renewcommand{\abstractname}{\textit{Abstract}}
\renewenvironment{abstract}{\small\bfseries\noindent\textit{Abstract}---}{\par}
\newenvironment{IEEEkeywords}{\small\bfseries\par\vspace{2pt}\noindent\textit{Index Terms}---}{\par\normalsize}
\newcommand{\IEEEPARstart}[2]{#1#2}
\newcommand{\IEEEtriggeratref}[1]{}
\newcommand{\IEEEauthorblockN}[1]{#1}
\newcommand{\IEEEauthorblockA}[1]{\\ \small #1}
\renewcommand{\section}{\@startsection{section}{1}{\z@}{2.2ex plus .5ex}{1.2ex}{\centering\normalsize\scshape}}
\renewcommand{\subsection}{\@startsection{subsection}{2}{\z@}{2ex plus .3ex}{1ex}{\normalsize\itshape}}
\renewcommand{\thesection}{\Roman{section}}
\renewcommand{\thesubsection}{\Alph{subsection}}
\renewcommand{\maketitle}{\twocolumn[\begin{center}{\LARGE\@title\par}\vspace{1.2ex}{\normalsize\@author\par}\end{center}\vspace{1ex}]}
\def\@maketitle{}
\renewcommand{\refname}{References}
\AtBeginDocument{\small\normalsize}
\renewenvironment{thebibliography}[1]{\section*{\refname}\footnotesize\list{\@biblabel{\@arabic\c@enumiv}}{\settowidth\labelwidth{\@biblabel{#1}}\leftmargin\labelwidth\advance\leftmargin\labelsep\itemsep 1pt\parsep 0pt\usecounter{enumiv}\let\p@enumiv\@empty\renewcommand\theenumiv{\@arabic\c@enumiv}}\sloppy\clubpenalty4000\@clubpenalty\clubpenalty\widowpenalty4000\sfcode`\.\@m}{\def\@noitemerr{\@latex@warning{Empty `thebibliography' environment}}\endlist}

<?php
/**
 * smalot/pdfparser v2.15.0; upstream commit 5554d3d8e075332e591b6f16923ebc8bc0823e07.
 * Source: https://github.com/smalot/pdfparser/tree/v2.15.0
 * Distributed under LGPL-3.0-or-later; copyright notices are retained in each file.
 * Local changes: namespace Smalot\\PdfParser -> FeliceHplVendor\\PdfParser;
 * file layout flattened (pdf_vendor_<relative class path>.php); no other modifications.
 * The library remains replaceable as a separate group of files.
 * Original paths and Git blob SHAs:
 * pdf_vendor_Config.php <- src/Smalot/PdfParser/Config.php (03f685f1769ab907e95e782543f852cf2ae229cf)
 * pdf_vendor_Document.php <- src/Smalot/PdfParser/Document.php (1fad8b1ba77e6132e8350021f13e407286cf4ab6)
 * pdf_vendor_Element.php <- src/Smalot/PdfParser/Element.php (806603037edbcd6451b5c0ce7259da1cee809074)
 * pdf_vendor_Element_ElementArray.php <- src/Smalot/PdfParser/Element/ElementArray.php (b54bf8430ea26c41ba6e0cc4396122bd93f9b82e)
 * pdf_vendor_Element_ElementBoolean.php <- src/Smalot/PdfParser/Element/ElementBoolean.php (55fb46389c66fda8d80cb9841eb922d2bc2156f6)
 * pdf_vendor_Element_ElementDate.php <- src/Smalot/PdfParser/Element/ElementDate.php (f1f2df6f8d23a39408640d2637bc81427fcd166a)
 * pdf_vendor_Element_ElementHexa.php <- src/Smalot/PdfParser/Element/ElementHexa.php (3fc3413681ca46a3b3cf18259ac712c9350c5264)
 * pdf_vendor_Element_ElementMissing.php <- src/Smalot/PdfParser/Element/ElementMissing.php (d2fc0008148a267bad2ecc2f8f7bea1ed3300adc)
 * pdf_vendor_Element_ElementName.php <- src/Smalot/PdfParser/Element/ElementName.php (6e8d97aca7d560ec4345620cfd79e73415a5b298)
 * pdf_vendor_Element_ElementNull.php <- src/Smalot/PdfParser/Element/ElementNull.php (9af88434bfd4a4fe646801f460d20f49f5258004)
 * pdf_vendor_Element_ElementNumeric.php <- src/Smalot/PdfParser/Element/ElementNumeric.php (5454acc0d9737aabf70eaa617fc07fd2296acf97)
 * pdf_vendor_Element_ElementString.php <- src/Smalot/PdfParser/Element/ElementString.php (011bcf46e3e12b767ccadf302970e481dd68a84a)
 * pdf_vendor_Element_ElementStruct.php <- src/Smalot/PdfParser/Element/ElementStruct.php (c37b6da47531ed9ed220c801cce4aa95061c064c)
 * pdf_vendor_Element_ElementXRef.php <- src/Smalot/PdfParser/Element/ElementXRef.php (ebba71a15d94906971926b1f4b9c9331198fcb05)
 * pdf_vendor_Encoding.php <- src/Smalot/PdfParser/Encoding.php (511411b8f6b71030b96b8aa7541175715e64e3bf)
 * pdf_vendor_Encoding_AbstractEncoding.php <- src/Smalot/PdfParser/Encoding/AbstractEncoding.php (aea9c02088bd3cf71865b6e105d83e58b9454699)
 * pdf_vendor_Encoding_EncodingLocator.php <- src/Smalot/PdfParser/Encoding/EncodingLocator.php (0e49ddb824b355e923250753b59fe8fa8164753c)
 * pdf_vendor_Encoding_ISOLatin1Encoding.php <- src/Smalot/PdfParser/Encoding/ISOLatin1Encoding.php (327a0db8480587951f79bb87d297353120964f47)
 * pdf_vendor_Encoding_ISOLatin9Encoding.php <- src/Smalot/PdfParser/Encoding/ISOLatin9Encoding.php (616a0f55029c9edaa6916d06ea2b45d9025cf118)
 * pdf_vendor_Encoding_MacRomanEncoding.php <- src/Smalot/PdfParser/Encoding/MacRomanEncoding.php (c47131c926d63ff9625b5888393a549e6b9824bb)
 * pdf_vendor_Encoding_PDFDocEncoding.php <- src/Smalot/PdfParser/Encoding/PDFDocEncoding.php (70bc48cb75d1e921e5e2ad624c111ee27b83a7e0)
 * pdf_vendor_Encoding_PostScriptGlyphs.php <- src/Smalot/PdfParser/Encoding/PostScriptGlyphs.php (fbe1af4ba67eab4b87df7587ad5f6f9d8641d619)
 * pdf_vendor_Encoding_StandardEncoding.php <- src/Smalot/PdfParser/Encoding/StandardEncoding.php (01d0a1c40dba02ad60823145bc13355dc9f84e75)
 * pdf_vendor_Encoding_WinAnsiEncoding.php <- src/Smalot/PdfParser/Encoding/WinAnsiEncoding.php (1938f555055519acab52f3e0aaa8df36c5131c17)
 * pdf_vendor_Exception_EmptyPdfException.php <- src/Smalot/PdfParser/Exception/EmptyPdfException.php (9eda9ce2edaf9153be00d79b3d56c0ca021e212b)
 * pdf_vendor_Exception_EncodingNotFoundException.php <- src/Smalot/PdfParser/Exception/EncodingNotFoundException.php (c43a66c189d82f2a186322044c2fa43fa53aa22c)
 * pdf_vendor_Exception_InvalidDictionaryObjectException.php <- src/Smalot/PdfParser/Exception/InvalidDictionaryObjectException.php (745bd5742cdb250d18acc8058fcc43df7bfe8dc2)
 * pdf_vendor_Exception_MissingCatalogException.php <- src/Smalot/PdfParser/Exception/MissingCatalogException.php (d29cdc9054cb38960b8e5f394a271a0d135f4f01)
 * pdf_vendor_Exception_MissingPdfHeaderException.php <- src/Smalot/PdfParser/Exception/MissingPdfHeaderException.php (1dc7a733004b6bc761fc69f514927d85c9371f54)
 * pdf_vendor_Exception_NotImplementedException.php <- src/Smalot/PdfParser/Exception/NotImplementedException.php (a670044772212d90719cb2ae187a18987026c5eb)
 * pdf_vendor_Font.php <- src/Smalot/PdfParser/Font.php (88fcc2f4ce557dae87c43772be1b00d31aee6e2b)
 * pdf_vendor_Font_FontCIDFontType0.php <- src/Smalot/PdfParser/Font/FontCIDFontType0.php (310c44cf4f9e4902f77e5da97f8145a1568e8929)
 * pdf_vendor_Font_FontCIDFontType2.php <- src/Smalot/PdfParser/Font/FontCIDFontType2.php (077d6e7a3b82ed305fae5313da50f2c5549d6d98)
 * pdf_vendor_Font_FontTrueType.php <- src/Smalot/PdfParser/Font/FontTrueType.php (8a55c00453546c315a4e255bac18a7e07e43764c)
 * pdf_vendor_Font_FontType0.php <- src/Smalot/PdfParser/Font/FontType0.php (4e5cc6db7630390de0f4ea7cbac653b49645d415)
 * pdf_vendor_Font_FontType1.php <- src/Smalot/PdfParser/Font/FontType1.php (ee93e6918f289889dfda012ca48539b67d530f29)
 * pdf_vendor_Font_FontType3.php <- src/Smalot/PdfParser/Font/FontType3.php (08f8da048c802a9f5285884fbd49d5f75976c9ef)
 * pdf_vendor_Header.php <- src/Smalot/PdfParser/Header.php (b58773a5b3c7223d6ec9d91bd855e98fe2b8ffd1)
 * pdf_vendor_PDFObject.php <- src/Smalot/PdfParser/PDFObject.php (74c7bec1a97b5722bbbcf04982647f7a5ec1e12b)
 * pdf_vendor_Page.php <- src/Smalot/PdfParser/Page.php (7372c3bd1dc015002a6a2ce50609eec8bde8f28f)
 * pdf_vendor_Pages.php <- src/Smalot/PdfParser/Pages.php (051064c99fae7d30866006b99f358a2b1ed2ce3b)
 * pdf_vendor_Parser.php <- src/Smalot/PdfParser/Parser.php (977a564e25f99171904e5e0e95306d85554c0825)
 * pdf_vendor_RawData_FilterHelper.php <- src/Smalot/PdfParser/RawData/FilterHelper.php (5b81604eac891332b8387d0ed0996527c957dc4e)
 * pdf_vendor_RawData_RawDataParser.php <- src/Smalot/PdfParser/RawData/RawDataParser.php (09be88f0329752a315e7e44d513f085aaa71db6b)
 * pdf_vendor_XObject_Form.php <- src/Smalot/PdfParser/XObject/Form.php (8e60647fe900294303cd8b7bbe4d3c5a2134ae24)
 * pdf_vendor_XObject_Image.php <- src/Smalot/PdfParser/XObject/Image.php (6dc6b0a6072ed939192e76b4f5ce430637657533)
 *
 *                    GNU LESSER GENERAL PUBLIC LICENSE
 *                        Version 3, 29 June 2007
 * 
 *  Copyright (C) 2007 Free Software Foundation, Inc. <http://fsf.org/>
 *  Everyone is permitted to copy and distribute verbatim copies
 *  of this license document, but changing it is not allowed.
 * 
 * 
 *   This version of the GNU Lesser General Public License incorporates
 * the terms and conditions of version 3 of the GNU General Public
 * License, supplemented by the additional permissions listed below.
 * 
 *   0. Additional Definitions.
 * 
 *   As used herein, "this License" refers to version 3 of the GNU Lesser
 * General Public License, and the "GNU GPL" refers to version 3 of the GNU
 * General Public License.
 * 
 *   "The Library" refers to a covered work governed by this License,
 * other than an Application or a Combined Work as defined below.
 * 
 *   An "Application" is any work that makes use of an interface provided
 * by the Library, but which is not otherwise based on the Library.
 * Defining a subclass of a class defined by the Library is deemed a mode
 * of using an interface provided by the Library.
 * 
 *   A "Combined Work" is a work produced by combining or linking an
 * Application with the Library.  The particular version of the Library
 * with which the Combined Work was made is also called the "Linked
 * Version".
 * 
 *   The "Minimal Corresponding Source" for a Combined Work means the
 * Corresponding Source for the Combined Work, excluding any source code
 * for portions of the Combined Work that, considered in isolation, are
 * based on the Application, and not on the Linked Version.
 * 
 *   The "Corresponding Application Code" for a Combined Work means the
 * object code and/or source code for the Application, including any data
 * and utility programs needed for reproducing the Combined Work from the
 * Application, but excluding the System Libraries of the Combined Work.
 * 
 *   1. Exception to Section 3 of the GNU GPL.
 * 
 *   You may convey a covered work under sections 3 and 4 of this License
 * without being bound by section 3 of the GNU GPL.
 * 
 *   2. Conveying Modified Versions.
 * 
 *   If you modify a copy of the Library, and, in your modifications, a
 * facility refers to a function or data to be supplied by an Application
 * that uses the facility (other than as an argument passed when the
 * facility is invoked), then you may convey a copy of the modified
 * version:
 * 
 *    a) under this License, provided that you make a good faith effort to
 *    ensure that, in the event an Application does not supply the
 *    function or data, the facility still operates, and performs
 *    whatever part of its purpose remains meaningful, or
 * 
 *    b) under the GNU GPL, with none of the additional permissions of
 *    this License applicable to that copy.
 * 
 *   3. Object Code Incorporating Material from Library Header Files.
 * 
 *   The object code form of an Application may incorporate material from
 * a header file that is part of the Library.  You may convey such object
 * code under terms of your choice, provided that, if the incorporated
 * material is not limited to numerical parameters, data structure
 * layouts and accessors, or small macros, inline functions and templates
 * (ten or fewer lines in length), you do both of the following:
 * 
 *    a) Give prominent notice with each copy of the object code that the
 *    Library is used in it and that the Library and its use are
 *    covered by this License.
 * 
 *    b) Accompany the object code with a copy of the GNU GPL and this license
 *    document.
 * 
 *   4. Combined Works.
 * 
 *   You may convey a Combined Work under terms of your choice that,
 * taken together, effectively do not restrict modification of the
 * portions of the Library contained in the Combined Work and reverse
 * engineering for debugging such modifications, if you also do each of
 * the following:
 * 
 *    a) Give prominent notice with each copy of the Combined Work that
 *    the Library is used in it and that the Library and its use are
 *    covered by this License.
 * 
 *    b) Accompany the Combined Work with a copy of the GNU GPL and this license
 *    document.
 * 
 *    c) For a Combined Work that displays copyright notices during
 *    execution, include the copyright notice for the Library among
 *    these notices, as well as a reference directing the user to the
 *    copies of the GNU GPL and this license document.
 * 
 *    d) Do one of the following:
 * 
 *        0) Convey the Minimal Corresponding Source under the terms of this
 *        License, and the Corresponding Application Code in a form
 *        suitable for, and under terms that permit, the user to
 *        recombine or relink the Application with a modified version of
 *        the Linked Version to produce a modified Combined Work, in the
 *        manner specified by section 6 of the GNU GPL for conveying
 *        Corresponding Source.
 * 
 *        1) Use a suitable shared library mechanism for linking with the
 *        Library.  A suitable mechanism is one that (a) uses at run time
 *        a copy of the Library already present on the user's computer
 *        system, and (b) will operate properly with a modified version
 *        of the Library that is interface-compatible with the Linked
 *        Version.
 * 
 *    e) Provide Installation Information, but only if you would otherwise
 *    be required to provide such information under section 6 of the
 *    GNU GPL, and only to the extent that such information is
 *    necessary to install and execute a modified version of the
 *    Combined Work produced by recombining or relinking the
 *    Application with a modified version of the Linked Version. (If
 *    you use option 4d0, the Installation Information must accompany
 *    the Minimal Corresponding Source and Corresponding Application
 *    Code. If you use option 4d1, you must provide the Installation
 *    Information in the manner specified by section 6 of the GNU GPL
 *    for conveying Corresponding Source.)
 * 
 *   5. Combined Libraries.
 * 
 *   You may place library facilities that are a work based on the
 * Library side by side in a single library together with other library
 * facilities that are not Applications and are not covered by this
 * License, and convey such a combined library under terms of your
 * choice, if you do both of the following:
 * 
 *    a) Accompany the combined library with a copy of the same work based
 *    on the Library, uncombined with any other library facilities,
 *    conveyed under the terms of this License.
 * 
 *    b) Give prominent notice with the combined library that part of it
 *    is a work based on the Library, and explaining where to find the
 *    accompanying uncombined form of the same work.
 * 
 *   6. Revised Versions of the GNU Lesser General Public License.
 * 
 *   The Free Software Foundation may publish revised and/or new versions
 * of the GNU Lesser General Public License from time to time. Such new
 * versions will be similar in spirit to the present version, but may
 * differ in detail to address new problems or concerns.
 * 
 *   Each version is given a distinguishing version number. If the
 * Library as you received it specifies that a certain numbered version
 * of the GNU Lesser General Public License "or any later version"
 * applies to it, you have the option of following the terms and
 * conditions either of that published version or of any later version
 * published by the Free Software Foundation. If the Library as you
 * received it does not specify a version number of the GNU Lesser
 * General Public License, you may choose any version of the GNU Lesser
 * General Public License ever published by the Free Software Foundation.
 * 
 *   If the Library as you received it specifies that a proxy can decide
 * whether future versions of the GNU Lesser General Public License shall
 * apply, that proxy's public statement of acceptance of any version is
 * permanent authorization for you to choose that version for the
 * Library.
 * 
 */


#?-------------------------------------------------------------------------------------------------------------------------------------------------------------
#?  Standalone copy of a model
#?
#?  Standalone(model, library).save(output)
#?
#?  Copies the model as a file that does not need the libraries any more (BreakLinks on the copy, the source is never
#?  modified). The copy gets its own name inside the file. With break_links=False it is only a copy : links kept.
#?-------------------------------------------------------------------------------------------------------------------------------------------------------------
import  os

from    .break_links    import  BreakLinks
from    .plecs_file     import  Document, encode, indent_of, apply_edits, write_text


class Standalone:
    """
    Standalone copy of a model.

    Args:
        model     (str)             : model file.
        libraries                   : library file, folder of libraries, or a list of them.
        rename      (bool)          : write the name of the copy in the file ('Name' field).
        break_links (bool)          : True (default) : break the library links of the copy.
                                      False          : plain copy, links kept (libraries are not read).

    Use:
        Standalone(model, library).save(output)                     # output = None : '<model>_standalone.plecs' next to the model
        Standalone(model, library, break_links=False).save(output)  # copy only, links kept
    """

    def __init__(self, model, libraries, rename=True, break_links=True):
        self.model, self.libraries, self.rename, self.break_links = str(model), libraries, rename, break_links
        self.links  = None                                                  # BreakLinks of the last save (report : .links.report)

    def save(self, output=None):
        """ Write the copy. Returns its path. """
        if output is None:
            stem, ext   = os.path.splitext(self.model)
            output      = stem + "_standalone" + ext
        if os.path.abspath(output) == os.path.abspath(self.model):
            raise ValueError("the standalone copy can not overwrite the source model : %s" % output)
        name        = os.path.splitext(os.path.basename(output))[0] if self.rename else None
        if self.break_links:
            self.links  = BreakLinks(self.model, self.libraries, name=name)
            return self.links.save(output)

        # copy only : the model text with just the new name written in it
        self.links  = None
        doc         = Document.load(self.model)
        field       = doc.plecs.field("Name")
        edits       = []
        if name is not None and field is not None:
            edits.append((field.vstart, field.end, encode(name, indent_of(doc.text, field.vstart)).replace("\n", doc.newline)))
        write_text(output, apply_edits(doc.text, edits))
        return output

    @property
    def report(self)    :   return self.links.report if self.links else None
